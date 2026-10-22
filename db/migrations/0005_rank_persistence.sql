-- C's relational storage for B's existing v1 prediction/rank handoff.
-- Existing applied migrations and wire contracts remain unchanged.
CREATE TABLE opportunities (
    id uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses(id),
    location_id uuid,
    service text NOT NULL CHECK (length(service) BETWEEN 1 AND 100),
    state text NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'closed')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (id, business_id, service),
    FOREIGN KEY (business_id, location_id) REFERENCES locations(business_id, id)
);
CREATE UNIQUE INDEX opportunities_active_scope_idx
    ON opportunities (business_id, location_id, service) NULLS NOT DISTINCT
    WHERE state = 'active';

CREATE TABLE campaigns (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 300),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE feature_snapshots (
    feature_hash text PRIMARY KEY CHECK (feature_hash ~ '^[a-f0-9]{64}$'),
    business_id uuid NOT NULL REFERENCES businesses(id),
    service text NOT NULL CHECK (length(service) BETWEEN 1 AND 100),
    cutoff_at timestamptz NOT NULL CHECK (isfinite(cutoff_at)),
    -- Exact B feature packet/policy bytes live in the shared artifact store.
    payload_ref text NOT NULL CHECK (payload_ref = 'urn:sha256:' || feature_hash),
    UNIQUE (feature_hash, business_id, service)
);
CREATE INDEX feature_snapshots_business_idx ON feature_snapshots(business_id, cutoff_at DESC);

CREATE TABLE predictions (
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    -- Indexed projections always agree with the stored v1 document.
    id uuid GENERATED ALWAYS AS ((payload->>'prediction_id')::uuid) STORED PRIMARY KEY,
    business_id uuid GENERATED ALWAYS AS ((payload->>'business_id')::uuid) STORED NOT NULL,
    opportunity_id uuid GENERATED ALWAYS AS ((payload->>'opportunity_id')::uuid) STORED NOT NULL,
    service text GENERATED ALWAYS AS (payload->>'service') STORED NOT NULL,
    feature_hash text GENERATED ALWAYS AS (payload->>'feature_hash') STORED NOT NULL,
    model_revision text GENERATED ALWAYS AS (payload->>'model_revision') STORED NOT NULL,
    maturity text GENERATED ALWAYS AS (payload->>'maturity') STORED NOT NULL
        CHECK (maturity IN ('provisional', 'validated_need', 'validated_sales')),
    severity integer GENERATED ALWAYS AS ((payload->>'severity')::integer) STORED
        CHECK (severity BETWEEN 0 AND 4),
    p_paid_90 double precision GENERATED ALWAYS AS ((payload->>'p_paid_90')::double precision)
        STORED CHECK (p_paid_90 BETWEEN 0 AND 1),
    CHECK (payload->>'schema_version' IS NOT DISTINCT FROM '1.0'),
    CHECK (payload->>'model_id' IS NOT DISTINCT FROM 'IFM/K2-Type-0.9B'),
    CHECK (model_revision ~ '^[a-f0-9]{40}$'),
    CHECK ((maturity = 'validated_sales' AND p_paid_90 IS NOT NULL
                AND coalesce(length(payload->>'calibration_revision'), 0) > 0)
        OR (maturity <> 'validated_sales' AND p_paid_90 IS NULL)),
    FOREIGN KEY (opportunity_id, business_id, service)
        REFERENCES opportunities(id, business_id, service),
    FOREIGN KEY (feature_hash, business_id, service)
        REFERENCES feature_snapshots(feature_hash, business_id, service),
    UNIQUE (id, opportunity_id, business_id)
);
CREATE INDEX predictions_opportunity_idx ON predictions(opportunity_id);
CREATE INDEX predictions_feature_idx ON predictions(feature_hash);

CREATE TABLE ranking_runs (
    id uuid PRIMARY KEY,
    campaign_id uuid NOT NULL REFERENCES campaigns(id),
    mode text NOT NULL CHECK (mode IN ('need', 'sales')),
    maturity text NOT NULL CHECK (maturity IN ('provisional', 'validated')),
    cutoff_at timestamptz NOT NULL CHECK (isfinite(cutoff_at)),
    input_hash text NOT NULL CHECK (input_hash ~ '^[a-f0-9]{64}$'),
    model_revision text NOT NULL CHECK (model_revision ~ '^[a-f0-9]{40}$'),
    snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
    job_id uuid NOT NULL UNIQUE REFERENCES jobs(id),
    status text NOT NULL DEFAULT 'building' CHECK (status IN ('building', 'published')),
    published_at timestamptz,
    CHECK ((status = 'published') = (published_at IS NOT NULL)),
    UNIQUE (campaign_id, mode, id)
);
CREATE INDEX ranking_runs_campaign_idx ON ranking_runs(campaign_id, mode, cutoff_at DESC);

CREATE TABLE ranking_entries (
    run_id uuid NOT NULL REFERENCES ranking_runs(id),
    rank_position integer NOT NULL CHECK (rank_position > 0),
    business_id uuid NOT NULL REFERENCES businesses(id),
    opportunity_id uuid NOT NULL,
    prediction_id uuid NOT NULL,
    sort_reasons jsonb NOT NULL CHECK
        (jsonb_typeof(sort_reasons) = 'array' AND jsonb_array_length(sort_reasons) > 0),
    PRIMARY KEY (run_id, rank_position),
    UNIQUE (run_id, business_id),
    UNIQUE (run_id, opportunity_id),
    FOREIGN KEY (prediction_id, opportunity_id, business_id)
        REFERENCES predictions(id, opportunity_id, business_id)
);
CREATE INDEX ranking_entries_prediction_idx ON ranking_entries(prediction_id);
CREATE INDEX ranking_entries_opportunity_idx ON ranking_entries(opportunity_id);
CREATE INDEX ranking_entries_business_idx ON ranking_entries(business_id);

-- Need and sales lists have independent heads. Fixed-run pagination ignores this pointer.
CREATE TABLE campaign_rank_heads (
    campaign_id uuid NOT NULL,
    mode text NOT NULL,
    run_id uuid NOT NULL,
    PRIMARY KEY (campaign_id, mode),
    FOREIGN KEY (campaign_id, mode, run_id) REFERENCES ranking_runs(campaign_id, mode, id)
);
CREATE INDEX campaign_rank_heads_run_idx ON campaign_rank_heads(run_id);

CREATE FUNCTION bizdar_reject_snapshot_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'saved snapshot is immutable' USING ERRCODE = '55000';
END;
$$;
CREATE TRIGGER feature_snapshots_immutable BEFORE UPDATE OR DELETE ON feature_snapshots
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER predictions_immutable BEFORE UPDATE OR DELETE ON predictions
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER ranking_entries_immutable BEFORE UPDATE OR DELETE ON ranking_entries
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER ranking_runs_no_delete BEFORE DELETE ON ranking_runs
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER feature_snapshots_no_truncate BEFORE TRUNCATE ON feature_snapshots
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER predictions_no_truncate BEFORE TRUNCATE ON predictions
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER ranking_entries_no_truncate BEFORE TRUNCATE ON ranking_entries
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER ranking_runs_no_truncate BEFORE TRUNCATE ON ranking_runs
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();

CREATE FUNCTION bizdar_guard_rank_entry() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE state text;
BEGIN
    SELECT status INTO state FROM ranking_runs WHERE id = NEW.run_id FOR UPDATE;
    IF state IS DISTINCT FROM 'building' THEN
        RAISE EXCEPTION 'cannot append to a published or missing run' USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ranking_entries_building BEFORE INSERT ON ranking_entries
    FOR EACH ROW EXECUTE FUNCTION bizdar_guard_rank_entry();

CREATE FUNCTION bizdar_guard_rank_publication() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE actual jsonb;
BEGIN
    IF NEW.snapshot->>'schema_version' IS DISTINCT FROM '1.0'
        OR NEW.snapshot->>'run_id' IS DISTINCT FROM NEW.id::text
        OR NEW.snapshot->>'campaign_id' IS DISTINCT FROM NEW.campaign_id::text
        OR NEW.snapshot->>'mode' IS DISTINCT FROM NEW.mode
        OR NEW.snapshot->>'maturity' IS DISTINCT FROM NEW.maturity
        OR NEW.snapshot->>'input_hash' IS DISTINCT FROM NEW.input_hash
        OR NEW.snapshot->>'model_revision' IS DISTINCT FROM NEW.model_revision
        OR (NEW.snapshot->>'cutoff_at')::timestamptz IS DISTINCT FROM NEW.cutoff_at THEN
        RAISE EXCEPTION 'rank metadata does not match snapshot' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'building' THEN
            RAISE EXCEPTION 'new run must start building' USING ERRCODE = '55000';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status <> 'building' OR NEW.status <> 'published'
        OR (to_jsonb(NEW) - 'status' - 'published_at') <>
           (to_jsonb(OLD) - 'status' - 'published_at') THEN
        RAISE EXCEPTION 'saved run is immutable except initial publication' USING ERRCODE = '55000';
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_build_object(
        'business_id', business_id, 'opportunity_id', opportunity_id,
        'prediction_id', prediction_id, 'rank_position', rank_position,
        'sort_reasons', sort_reasons) ORDER BY rank_position), '[]'::jsonb)
    INTO actual FROM ranking_entries WHERE run_id = NEW.id;
    IF actual IS DISTINCT FROM NEW.snapshot->'entries'
        OR EXISTS (
            SELECT 1 FROM (
                SELECT rank_position, row_number() OVER (ORDER BY rank_position) AS expected
                FROM ranking_entries WHERE run_id = NEW.id
            ) e WHERE rank_position <> expected
        ) OR EXISTS (
            SELECT 1 FROM ranking_entries e JOIN predictions p ON p.id = e.prediction_id
            JOIN feature_snapshots f ON f.feature_hash = p.feature_hash
            WHERE e.run_id = NEW.id AND (f.cutoff_at > NEW.cutoff_at
                OR p.model_revision <> NEW.model_revision
                OR p.maturity <> CASE WHEN NEW.maturity = 'provisional' THEN 'provisional'
                    WHEN NEW.mode = 'sales' THEN 'validated_sales' ELSE 'validated_need' END)
        ) THEN
        RAISE EXCEPTION 'rank entries, features or maturity do not match snapshot'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER ranking_runs_publication BEFORE INSERT OR UPDATE ON ranking_runs
    FOR EACH ROW EXECUTE FUNCTION bizdar_guard_rank_publication();

CREATE FUNCTION bizdar_guard_rank_head() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM ranking_runs WHERE id = NEW.run_id AND status = 'published') THEN
        RAISE EXCEPTION 'campaign head must reference a published run' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER campaign_rank_heads_published BEFORE INSERT OR UPDATE ON campaign_rank_heads
    FOR EACH ROW EXECUTE FUNCTION bizdar_guard_rank_head();
