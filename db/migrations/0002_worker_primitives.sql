-- Single queue claim definition used by Python and future Go workers.
CREATE FUNCTION bizdar_claim_job(p_worker text, p_lease_seconds integer, p_types text[] DEFAULT NULL)
RETURNS SETOF jobs LANGUAGE plpgsql AS $$
BEGIN
    IF length(p_worker) NOT BETWEEN 1 AND 100 OR p_worker IS NULL
        OR p_lease_seconds NOT BETWEEN 1 AND 3600 OR p_lease_seconds IS NULL THEN
        RAISE EXCEPTION 'invalid worker or lease duration' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY
    WITH candidate AS (
        SELECT id FROM jobs
        WHERE status = 'pending' AND available_at <= clock_timestamp()
          AND attempt_count < max_attempts
          AND (p_types IS NULL OR job_type = ANY(p_types))
        ORDER BY available_at, created_at, id
        FOR UPDATE SKIP LOCKED LIMIT 1
    )
    UPDATE jobs j SET status = 'running', lease_token = gen_random_uuid(),
        lease_until = clock_timestamp() + make_interval(secs => p_lease_seconds),
        worker_id = p_worker, attempt_count = attempt_count + 1
    FROM candidate c WHERE j.id = c.id RETURNING j.*;
END;
$$;

CREATE FUNCTION bizdar_reap_jobs() RETURNS integer LANGUAGE plpgsql AS $$
DECLARE changed integer;
BEGIN
    WITH expired AS (
        SELECT id FROM jobs WHERE status = 'running' AND lease_until <= clock_timestamp()
        FOR UPDATE SKIP LOCKED
    )
    UPDATE jobs j SET status = CASE WHEN attempt_count >= max_attempts THEN 'dead' ELSE 'pending' END,
        available_at = clock_timestamp(), lease_token = NULL, lease_until = NULL, worker_id = NULL,
        last_error = jsonb_build_object('kind', 'lease_expired', 'retryable', true)
    FROM expired e WHERE j.id = e.id;
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END;
$$;

CREATE FUNCTION bizdar_reserve_budget(
    p_id uuid, p_budget uuid, p_requests bigint, p_bytes bigint,
    p_accounting text, p_job uuid DEFAULT NULL
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE b resource_budgets; existing budget_reservations;
BEGIN
    IF p_requests IS NULL OR p_bytes IS NULL OR p_requests < 0 OR p_bytes < 0
        OR p_accounting IS NULL OR p_accounting NOT IN ('exact', 'conservative') THEN
        RAISE EXCEPTION 'invalid reservation' USING ERRCODE = '22023';
    END IF;
    -- Always lock budget before reservation: consistent order avoids settlement deadlocks.
    SELECT * INTO b FROM resource_budgets WHERE id = p_budget FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'budget not found' USING ERRCODE = '22023'; END IF;
    SELECT * INTO existing FROM budget_reservations WHERE id = p_id;
    IF FOUND THEN
        IF existing.budget_id <> p_budget OR existing.request_allowance <> p_requests
            OR existing.byte_allowance <> p_bytes OR existing.accounting <> p_accounting
            OR existing.job_id IS DISTINCT FROM p_job THEN
            RAISE EXCEPTION 'reservation id reused with different inputs' USING ERRCODE = '22023';
        END IF;
        RETURN existing.id;
    END IF;
    IF clock_timestamp() < b.window_start OR clock_timestamp() >= b.window_end THEN
        RAISE EXCEPTION 'budget window inactive' USING ERRCODE = 'P0001';
    END IF;
    IF p_requests > b.max_requests - b.requests_committed
        OR p_bytes > b.max_bytes - b.bytes_committed THEN
        RAISE EXCEPTION 'budget exhausted' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO budget_reservations
        (id, budget_id, job_id, request_allowance, byte_allowance, accounting)
        VALUES (p_id, p_budget, p_job, p_requests, p_bytes, p_accounting);
    UPDATE resource_budgets SET requests_committed = requests_committed + p_requests,
        bytes_committed = bytes_committed + p_bytes WHERE id = p_budget;
    RETURN p_id;
END;
$$;

CREATE FUNCTION bizdar_settle_budget(p_id uuid, p_requests bigint, p_bytes bigint)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE b_id uuid; r budget_reservations;
BEGIN
    SELECT budget_id INTO b_id FROM budget_reservations WHERE id = p_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'reservation not found' USING ERRCODE = '22023'; END IF;
    PERFORM 1 FROM resource_budgets WHERE id = b_id FOR UPDATE;
    SELECT * INTO r FROM budget_reservations WHERE id = p_id FOR UPDATE;
    IF p_requests IS NULL OR p_bytes IS NULL OR p_requests < 0 OR p_bytes < 0
        OR p_requests > r.request_allowance OR p_bytes > r.byte_allowance THEN
        RAISE EXCEPTION 'actual usage exceeds reservation or is negative' USING ERRCODE = '22023';
    END IF;
    IF r.state = 'settled' THEN
        IF r.requests_used <> p_requests OR r.bytes_used <> p_bytes THEN
            RAISE EXCEPTION 'settlement cannot be changed' USING ERRCODE = '22023';
        END IF;
        RETURN;
    END IF;
    UPDATE resource_budgets
        SET requests_committed = requests_committed - (r.request_allowance - p_requests),
            bytes_committed = bytes_committed - (r.byte_allowance - p_bytes)
        WHERE id = b_id;
    UPDATE budget_reservations SET state = 'settled', requests_used = p_requests,
        bytes_used = p_bytes, settled_at = clock_timestamp() WHERE id = p_id;
END;
$$;

-- Deliberately no auto-refund on lease expiry: a crashed worker may have spent its allowance.
