-- Additive migration: every worker language uses the same queue transitions.
ALTER TABLE jobs ADD COLUMN extensions jsonb NOT NULL DEFAULT '{}'
    CHECK (jsonb_typeof(extensions) = 'object');
ALTER TABLE jobs ADD CONSTRAINT jobs_contract_type CHECK (job_type IN (
    'catalog_search', 'web_search', 'metadata_validate', 'distribution_preview',
    'mapping_validate', 'ingest', 'identity_resolve', 'evidence_capture',
    'evidence_extract', 'score', 'rank_refresh'
));

CREATE FUNCTION bizdar_enqueue_job(
    p_id uuid, p_version text, p_type text, p_fingerprint text, p_payload text,
    p_available timestamptz, p_entity uuid, p_mission uuid,
    p_max_attempts integer, p_extensions jsonb
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE inserted_id uuid;
BEGIN
    INSERT INTO jobs (id, schema_version, job_type, input_fingerprint, payload_ref,
        available_at, entity_id, mission_id, max_attempts, extensions)
    VALUES (p_id, p_version, p_type, p_fingerprint, p_payload,
        p_available, p_entity, p_mission, p_max_attempts, p_extensions)
    ON CONFLICT (job_type, input_fingerprint) DO UPDATE SET id = jobs.id
    WHERE jobs.payload_ref = EXCLUDED.payload_ref
      AND jobs.entity_id IS NOT DISTINCT FROM EXCLUDED.entity_id
      AND jobs.mission_id IS NOT DISTINCT FROM EXCLUDED.mission_id
      AND jobs.max_attempts = EXCLUDED.max_attempts
      AND jobs.extensions = EXCLUDED.extensions
    RETURNING id INTO inserted_id;
    IF inserted_id IS NULL THEN
        RAISE EXCEPTION 'fingerprint reused with different job inputs' USING ERRCODE = 'BZ001';
    END IF;
    RETURN inserted_id;
END;
$$;

-- Preserve the metadata already permitted by the budget wire contract as well.
ALTER TABLE budget_reservations ADD COLUMN extensions jsonb NOT NULL DEFAULT '{}'
    CHECK (jsonb_typeof(extensions) = 'object');

CREATE FUNCTION bizdar_reserve_budget(
    p_id uuid, p_budget uuid, p_requests bigint, p_bytes bigint,
    p_accounting text, p_job uuid, p_extensions jsonb
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE b resource_budgets; existing budget_reservations;
BEGIN
    IF p_requests IS NULL OR p_bytes IS NULL OR p_requests < 0 OR p_bytes < 0
        OR p_accounting IS NULL OR p_accounting NOT IN ('exact', 'conservative')
        OR p_extensions IS NULL OR jsonb_typeof(p_extensions) <> 'object' THEN
        RAISE EXCEPTION 'invalid reservation' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO b FROM resource_budgets WHERE id = p_budget FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'budget not found' USING ERRCODE = '22023'; END IF;
    SELECT * INTO existing FROM budget_reservations WHERE id = p_id;
    IF FOUND THEN
        IF existing.budget_id <> p_budget OR existing.request_allowance <> p_requests
            OR existing.byte_allowance <> p_bytes OR existing.accounting <> p_accounting
            OR existing.job_id IS DISTINCT FROM p_job OR existing.extensions <> p_extensions THEN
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
        (id, budget_id, job_id, request_allowance, byte_allowance, accounting, extensions)
        VALUES (p_id, p_budget, p_job, p_requests, p_bytes, p_accounting, p_extensions);
    UPDATE resource_budgets SET requests_committed = requests_committed + p_requests,
        bytes_committed = bytes_committed + p_bytes WHERE id = p_budget;
    RETURN p_id;
END;
$$;

-- Existing callers keep working; all new clients send metadata explicitly.
CREATE OR REPLACE FUNCTION bizdar_reserve_budget(
    p_id uuid, p_budget uuid, p_requests bigint, p_bytes bigint,
    p_accounting text, p_job uuid DEFAULT NULL
) RETURNS uuid LANGUAGE sql AS $$
    SELECT bizdar_reserve_budget(p_id,p_budget,p_requests,p_bytes,p_accounting,p_job,'{}'::jsonb);
$$;

-- Lock first, then read the server clock. A blocked call must not revive an
-- expired lease using a timestamp taken before the lock was acquired.
CREATE FUNCTION bizdar_heartbeat_job(p_id uuid, p_token uuid, p_seconds integer)
RETURNS timestamptz LANGUAGE plpgsql AS $$
DECLARE j jobs; next_deadline timestamptz;
BEGIN
    IF p_seconds IS NULL OR p_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'invalid lease duration' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO j FROM jobs WHERE id = p_id FOR UPDATE;
    IF NOT FOUND OR j.status <> 'running' OR j.lease_token IS DISTINCT FROM p_token
        OR j.lease_until <= clock_timestamp() THEN
        RAISE EXCEPTION 'job lease is no longer current' USING ERRCODE = 'BZ002';
    END IF;
    next_deadline := greatest(j.lease_until, clock_timestamp() + make_interval(secs => p_seconds));
    UPDATE jobs SET lease_until = next_deadline WHERE id = p_id;
    RETURN next_deadline;
END;
$$;

CREATE FUNCTION bizdar_finish_job(p_id uuid, p_token uuid, p_result text)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE j jobs;
BEGIN
    IF p_result IS NULL OR length(p_result) NOT BETWEEN 1 AND 4096 THEN
        RAISE EXCEPTION 'invalid result reference' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO j FROM jobs WHERE id = p_id FOR UPDATE;
    IF NOT FOUND OR j.status <> 'running' OR j.lease_token IS DISTINCT FROM p_token
        OR j.lease_until <= clock_timestamp() THEN
        RAISE EXCEPTION 'job lease is no longer current' USING ERRCODE = 'BZ002';
    END IF;
    UPDATE jobs SET status = 'succeeded', result_ref = p_result,
        completed_at = clock_timestamp(), lease_token = NULL,
        lease_until = NULL, worker_id = NULL WHERE id = p_id;
END;
$$;

CREATE FUNCTION bizdar_fail_job(
    p_id uuid, p_token uuid, p_kind text, p_retryable boolean, p_available timestamptz
) RETURNS void LANGUAGE plpgsql AS $$
DECLARE j jobs;
BEGIN
    IF p_kind IS NULL OR length(p_kind) NOT BETWEEN 1 AND 100
        OR p_retryable IS NULL OR p_available IS NULL OR NOT isfinite(p_available) THEN
        RAISE EXCEPTION 'invalid failure metadata' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO j FROM jobs WHERE id = p_id FOR UPDATE;
    IF NOT FOUND OR j.status <> 'running' OR j.lease_token IS DISTINCT FROM p_token
        OR j.lease_until <= clock_timestamp() THEN
        RAISE EXCEPTION 'job lease is no longer current' USING ERRCODE = 'BZ002';
    END IF;
    UPDATE jobs SET status = CASE
        WHEN p_retryable AND attempt_count < max_attempts THEN 'pending' ELSE 'dead' END,
        available_at = p_available,
        last_error = jsonb_build_object('kind', p_kind, 'retryable', p_retryable),
        lease_token = NULL, lease_until = NULL, worker_id = NULL WHERE id = p_id;
END;
$$;
