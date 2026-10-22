-- Exact monetary values reject excessive precision rather than rounding on assignment.
CREATE DOMAIN bizdar_money AS numeric CHECK (
    VALUE >= 0 AND VALUE < 1000000000000 AND scale(VALUE) <= 6
);
ALTER TABLE opportunities ADD CONSTRAINT opportunities_id_business_unique UNIQUE(id,business_id);
CREATE TABLE offer_versions (
    id uuid PRIMARY KEY,
    service text NOT NULL CHECK (length(service) BETWEEN 1 AND 100),
    label text NOT NULL CHECK (length(label) BETWEEN 1 AND 300),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    quoted_amount bizdar_money NOT NULL,
    delivery_commitment text NOT NULL CHECK (length(delivery_commitment) BETWEEN 1 AND 4000),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(id,service)
);
ALTER TABLE campaigns ADD COLUMN offer_id uuid REFERENCES offer_versions(id);
ALTER TABLE campaigns ADD COLUMN channel text CHECK
    (channel IN ('email','phone','website_form','social','in_person'));

CREATE TABLE opportunity_reviews (
    id uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses(id),
    opportunity_id uuid NOT NULL,
    campaign_id uuid NOT NULL REFERENCES campaigns(id),
    offer_id uuid NOT NULL,
    service text NOT NULL,
    actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 100),
    evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 4096),
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY(opportunity_id,business_id,service) REFERENCES opportunities(id,business_id,service),
    FOREIGN KEY(offer_id,service) REFERENCES offer_versions(id,service),
    UNIQUE(id,business_id,opportunity_id,campaign_id,offer_id)
);
CREATE TABLE outreach_attempts (
    id uuid PRIMARY KEY,
    review_id uuid NOT NULL,
    business_id uuid NOT NULL REFERENCES businesses(id),
    opportunity_id uuid NOT NULL,
    campaign_id uuid NOT NULL,
    offer_id uuid NOT NULL,
    channel text NOT NULL CHECK (channel IN ('email','phone','website_form','social','in_person')),
    attempted_at timestamptz NOT NULL CHECK (isfinite(attempted_at)),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 100),
    domain text,
    contact_hash text CHECK (contact_hash ~ '^[a-f0-9]{64}$'),
    eligibility_snapshot jsonb NOT NULL CHECK (jsonb_typeof(eligibility_snapshot)='object'),
    evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 4096),
    FOREIGN KEY(review_id,business_id,opportunity_id,campaign_id,offer_id)
        REFERENCES opportunity_reviews(id,business_id,opportunity_id,campaign_id,offer_id),
    UNIQUE(id,business_id,opportunity_id)
);
CREATE INDEX outreach_attempts_campaign_idx ON outreach_attempts(campaign_id,attempted_at DESC);
CREATE INDEX outreach_attempts_opportunity_idx ON outreach_attempts(opportunity_id,attempted_at DESC);
CREATE INDEX opportunity_reviews_opportunity_idx ON opportunity_reviews(opportunity_id,reviewed_at DESC);

CREATE TABLE sales_events (
    id uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses(id),
    opportunity_id uuid,
    attempt_id uuid,
    event_type text NOT NULL CHECK
        (event_type IN ('reply','meeting','proposal','payment','refund','rejection','opt_out')),
    event_at timestamptz NOT NULL CHECK (isfinite(event_at)),
    recorded_at timestamptz NOT NULL CHECK (isfinite(recorded_at)),
    ingested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    amount bizdar_money,
    currency text CHECK (currency ~ '^[A-Z]{3}$'),
    payment_kind text CHECK (payment_kind IN ('deposit','final')),
    refund_of uuid REFERENCES sales_events(id),
    correction_of uuid UNIQUE REFERENCES sales_events(id),
    actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 100),
    evidence_ref text CHECK (length(evidence_ref) BETWEEN 1 AND 4096),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
    FOREIGN KEY(opportunity_id,business_id) REFERENCES opportunities(id,business_id),
    FOREIGN KEY(attempt_id,business_id,opportunity_id) REFERENCES outreach_attempts(id,business_id,opportunity_id),
    CHECK (attempt_id IS NULL OR opportunity_id IS NOT NULL),
    CHECK ((amount IS NULL) = (currency IS NULL)),
    CHECK ((event_type IN ('payment','refund') AND amount IS NOT NULL AND attempt_id IS NOT NULL
            AND evidence_ref IS NOT NULL)
        OR (event_type NOT IN ('payment','refund') AND amount IS NULL)),
    CHECK ((event_type='payment') = (payment_kind IS NOT NULL)),
    CHECK ((event_type='refund') = (refund_of IS NOT NULL)),
    CHECK (id IS DISTINCT FROM correction_of AND id IS DISTINCT FROM refund_of)
);
CREATE INDEX sales_events_attempt_idx ON sales_events(attempt_id,event_at);
CREATE INDEX sales_events_business_idx ON sales_events(business_id,event_at);
CREATE INDEX sales_events_refund_idx ON sales_events(refund_of);
CREATE VIEW current_sales_events AS
WITH RECURSIVE chain(root_id,event_id) AS (
    SELECT id,id FROM sales_events WHERE correction_of IS NULL
    UNION ALL
    SELECT c.root_id,e.id FROM chain c JOIN sales_events e ON e.correction_of=c.event_id
)
SELECT chain.root_id,e.* FROM chain JOIN sales_events e ON e.id=chain.event_id
WHERE NOT EXISTS(SELECT 1 FROM sales_events child WHERE child.correction_of=e.id);

CREATE TABLE cost_events (
    id uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses(id),
    opportunity_id uuid NOT NULL,
    campaign_id uuid NOT NULL REFERENCES campaigns(id),
    cost_type text NOT NULL CHECK (cost_type IN ('acquisition','sales','delivery','operator_time','other')),
    basis text NOT NULL CHECK (basis IN ('estimated','actual')),
    event_at timestamptz NOT NULL CHECK (isfinite(event_at)),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    amount bizdar_money,
    currency text CHECK (currency ~ '^[A-Z]{3}$'),
    operator_minutes numeric CHECK
        (operator_minutes >= 0 AND operator_minutes < 1000000 AND scale(operator_minutes) <= 3),
    correction_of uuid UNIQUE REFERENCES cost_events(id),
    actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 100),
    evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 4096),
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    FOREIGN KEY(opportunity_id,business_id) REFERENCES opportunities(id,business_id),
    CHECK ((amount IS NULL) = (currency IS NULL)),
    CHECK (amount IS NOT NULL OR (cost_type='operator_time' AND operator_minutes IS NOT NULL)),
    CHECK (id IS DISTINCT FROM correction_of)
);
CREATE INDEX cost_events_opportunity_idx ON cost_events(opportunity_id,event_at);
CREATE INDEX cost_events_campaign_idx ON cost_events(campaign_id,event_at);
CREATE VIEW current_cost_events AS
WITH RECURSIVE chain(root_id,event_id) AS (
    SELECT id,id FROM cost_events WHERE correction_of IS NULL
    UNION ALL
    SELECT c.root_id,e.id FROM chain c JOIN cost_events e ON e.correction_of=c.event_id
)
SELECT chain.root_id,e.* FROM chain JOIN cost_events e ON e.id=chain.event_id
WHERE NOT EXISTS(SELECT 1 FROM cost_events child WHERE child.correction_of=e.id);

CREATE TABLE audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 100),
    action text NOT NULL CHECK (length(action) BETWEEN 1 AND 100),
    entity_id uuid NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
    payload_sha256 text NOT NULL CHECK (payload_sha256 =
        encode(sha256(convert_to(payload::text,'UTF8')),'hex')),
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500)
);
CREATE INDEX audit_events_entity_idx ON audit_events(entity_id,recorded_at);

DO $$
DECLARE target text;
BEGIN
    FOREACH target IN ARRAY ARRAY['offer_versions','opportunity_reviews','outreach_attempts',
        'sales_events','cost_events','audit_events'] LOOP
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I FOR EACH ROW '
            'EXECUTE FUNCTION bizdar_reject_snapshot_mutation()',target || '_immutable',target);
        EXECUTE format('CREATE TRIGGER %I BEFORE TRUNCATE ON %I FOR EACH STATEMENT '
            'EXECUTE FUNCTION bizdar_reject_snapshot_mutation()',target || '_no_truncate',target);
    END LOOP;
END;
$$;

CREATE FUNCTION bizdar_validate_sales_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent sales_events; payment sales_events; offer_currency text;
BEGIN
    IF NEW.event_at > clock_timestamp() OR NEW.recorded_at > clock_timestamp()
        OR NEW.recorded_at < NEW.event_at THEN
        RAISE EXCEPTION 'sales event time must be observed and not recorded before effective time'
            USING ERRCODE='23514';
    END IF;
    IF NEW.attempt_id IS NOT NULL THEN
        -- Every correction/refund for this attempt serializes on the same row.
        PERFORM 1 FROM outreach_attempts WHERE id=NEW.attempt_id FOR UPDATE;
    END IF;
    IF NEW.correction_of IS NOT NULL THEN
        SELECT * INTO parent FROM sales_events WHERE id=NEW.correction_of;
        IF NOT FOUND OR (parent.business_id,parent.opportunity_id,parent.attempt_id,
                parent.event_type,parent.currency,parent.payment_kind,parent.refund_of)
            IS DISTINCT FROM (NEW.business_id,NEW.opportunity_id,NEW.attempt_id,
                NEW.event_type,NEW.currency,NEW.payment_kind,NEW.refund_of) THEN
            RAISE EXCEPTION 'sales correction must retain ownership and event semantics'
                USING ERRCODE='23514';
        END IF;
    END IF;
    IF NEW.event_type IN ('payment','refund') THEN
        SELECT o.currency INTO offer_currency FROM outreach_attempts a
            JOIN offer_versions o ON o.id=a.offer_id WHERE a.id=NEW.attempt_id;
        IF NEW.currency IS DISTINCT FROM offer_currency THEN
            RAISE EXCEPTION 'money currency must match the frozen offer' USING ERRCODE='23514';
        END IF;
    END IF;
    IF NEW.refund_of IS NOT NULL THEN
        SELECT * INTO payment FROM sales_events WHERE id=NEW.refund_of;
        IF NOT FOUND OR payment.event_type<>'payment' OR payment.correction_of IS NOT NULL
            OR (payment.business_id,payment.opportunity_id,payment.attempt_id,payment.currency)
            IS DISTINCT FROM (NEW.business_id,NEW.opportunity_id,NEW.attempt_id,NEW.currency) THEN
            RAISE EXCEPTION 'refund must reference its original payment and context'
                USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER sales_events_validate BEFORE INSERT ON sales_events
    FOR EACH ROW EXECUTE FUNCTION bizdar_validate_sales_event();

CREATE FUNCTION bizdar_check_refund_balance() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE payment_root uuid; paid numeric; refunded numeric;
BEGIN
    IF NEW.event_type='payment' THEN
        SELECT root_id INTO payment_root FROM current_sales_events WHERE id=NEW.id;
    ELSIF NEW.event_type='refund' THEN
        payment_root:=NEW.refund_of;
    ELSE RETURN NEW;
    END IF;
    SELECT amount INTO paid FROM current_sales_events WHERE root_id=payment_root;
    SELECT coalesce(sum(amount),0) INTO refunded FROM current_sales_events
        WHERE event_type='refund' AND refund_of=payment_root;
    IF paid IS NULL OR refunded>paid THEN
        RAISE EXCEPTION 'refunds exceed currently recorded payment' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER sales_events_balance AFTER INSERT ON sales_events
    FOR EACH ROW EXECUTE FUNCTION bizdar_check_refund_balance();

CREATE FUNCTION bizdar_validate_cost_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent cost_events; offer_currency text;
BEGIN
    IF NEW.basis='actual' AND NEW.event_at>clock_timestamp() THEN
        RAISE EXCEPTION 'actual cost cannot be in the future' USING ERRCODE='23514';
    END IF;
    IF NEW.correction_of IS NOT NULL THEN
        SELECT * INTO parent FROM cost_events WHERE id=NEW.correction_of;
        IF NOT FOUND OR (parent.business_id,parent.opportunity_id,parent.campaign_id,
                parent.cost_type,parent.basis,parent.currency)
            IS DISTINCT FROM (NEW.business_id,NEW.opportunity_id,NEW.campaign_id,
                NEW.cost_type,NEW.basis,NEW.currency) THEN
            RAISE EXCEPTION 'cost correction must retain context, currency and estimate/actual basis'
                USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER cost_events_validate BEFORE INSERT ON cost_events
    FOR EACH ROW EXECUTE FUNCTION bizdar_validate_cost_event();

CREATE FUNCTION bizdar_audit_ledger_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE body jsonb := to_jsonb(NEW);
BEGIN
    INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason)
        VALUES (NEW.actor,TG_TABLE_NAME || '.created',NEW.id,body,
            encode(sha256(convert_to(body::text,'UTF8')),'hex'),
            coalesce(body->>'reason','append-only workflow record'));
    RETURN NEW;
END;
$$;
DO $$
DECLARE target text;
BEGIN
    FOREACH target IN ARRAY ARRAY['opportunity_reviews','outreach_attempts','sales_events','cost_events'] LOOP
        EXECUTE format('CREATE TRIGGER %I AFTER INSERT ON %I FOR EACH ROW '
            'EXECUTE FUNCTION bizdar_audit_ledger_insert()',target || '_audit',target);
    END LOOP;
END;
$$;
