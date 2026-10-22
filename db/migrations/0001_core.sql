-- Immutable after application. IDs and evidence provenance precede domain algorithms.
CREATE TABLE discovery_missions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 300),
    config jsonb NOT NULL CHECK (jsonb_typeof(config) = 'object'),
    config_hash text NOT NULL CHECK (config_hash ~ '^[a-f0-9]{64}$'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE businesses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_name text NOT NULL CHECK (length(canonical_name) BETWEEN 1 AND 500),
    country text NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    parent_id uuid REFERENCES businesses(id),
    operating_state text NOT NULL DEFAULT 'unknown'
        CHECK (operating_state IN ('unknown', 'active', 'closed', 'disputed')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (parent_id IS DISTINCT FROM id)
);
CREATE INDEX businesses_parent_idx ON businesses(parent_id);

CREATE TABLE locations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses(id),
    address text,
    latitude double precision CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision CHECK (longitude BETWEEN -180 AND 180),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (business_id, id),
    CHECK ((latitude IS NULL) = (longitude IS NULL))
);

CREATE TABLE source_registry (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    base_url text NOT NULL CHECK (base_url ~ '^https?://'),
    policy_status text NOT NULL DEFAULT 'unknown'
        CHECK (policy_status IN ('unknown', 'allowed', 'denied')),
    policy_rule text,
    license_evidence_ref text,
    policy_valid_until timestamptz,
    CHECK (policy_status <> 'allowed' OR
        (policy_rule IS NOT NULL AND license_evidence_ref IS NOT NULL
         AND length(policy_rule) > 0 AND length(license_evidence_ref) > 0))
);

CREATE TABLE source_releases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id uuid NOT NULL REFERENCES source_registry(id),
    release_key text NOT NULL,
    manifest_hash text NOT NULL CHECK (manifest_hash ~ '^[a-f0-9]{64}$'),
    schema_hash text NOT NULL CHECK (schema_hash ~ '^[a-f0-9]{64}$'),
    captured_at timestamptz NOT NULL,
    UNIQUE (source_id, release_key)
);

CREATE TABLE source_records (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_release_id uuid NOT NULL REFERENCES source_releases(id),
    external_id text NOT NULL,
    raw_hash text NOT NULL CHECK (raw_hash ~ '^[a-f0-9]{64}$'),
    fields jsonb NOT NULL CHECK (jsonb_typeof(fields) = 'object'),
    business_id uuid REFERENCES businesses(id),
    UNIQUE (source_release_id, external_id)
);
CREATE INDEX source_records_business_idx ON source_records(business_id);

CREATE TABLE evidence_artifacts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    path text NOT NULL CHECK (path ~ '^sha256/[a-f0-9]{2}/[a-f0-9]{64}$'),
    source_url text NOT NULL CHECK (source_url ~ '^https?://'),
    mime_type text NOT NULL,
    byte_count bigint NOT NULL CHECK (byte_count >= 0),
    captured_at timestamptz NOT NULL,
    expires_at timestamptz,
    CHECK (path = 'sha256/' || left(sha256, 2) || '/' || sha256),
    UNIQUE (sha256, source_url, captured_at)
);

CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    schema_version text NOT NULL DEFAULT '1.0' CHECK (schema_version = '1.0'),
    job_type text NOT NULL CHECK (job_type ~ '^[a-z][a-z_]{1,63}$'),
    input_fingerprint text NOT NULL CHECK (input_fingerprint ~ '^[a-f0-9]{64}$'),
    payload_ref text NOT NULL CHECK
        (payload_ref ~ '^(urn:sha256:[a-f0-9]{64}|record:[a-f0-9-]{36})$'),
    entity_id uuid REFERENCES businesses(id),
    mission_id uuid REFERENCES discovery_missions(id),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'succeeded', 'dead')),
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 100),
    lease_token uuid,
    lease_until timestamptz,
    worker_id text,
    result_ref text,
    last_error jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    UNIQUE (job_type, input_fingerprint),
    CHECK ((status = 'running') =
        (lease_token IS NOT NULL AND lease_until IS NOT NULL AND worker_id IS NOT NULL)),
    CHECK (status = 'running' OR
        (lease_token IS NULL AND lease_until IS NULL AND worker_id IS NULL))
);
CREATE INDEX jobs_ready_idx ON jobs(available_at, created_at, id) WHERE status = 'pending';
CREATE INDEX jobs_expired_idx ON jobs(lease_until) WHERE status = 'running';
CREATE INDEX jobs_entity_idx ON jobs(entity_id);
CREATE INDEX jobs_mission_idx ON jobs(mission_id);

CREATE TABLE resource_budgets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scope_key text NOT NULL,
    window_start timestamptz NOT NULL,
    window_end timestamptz NOT NULL,
    max_requests bigint NOT NULL CHECK (max_requests >= 0),
    max_bytes bigint NOT NULL CHECK (max_bytes >= 0),
    requests_committed bigint NOT NULL DEFAULT 0 CHECK (requests_committed >= 0),
    bytes_committed bigint NOT NULL DEFAULT 0 CHECK (bytes_committed >= 0),
    UNIQUE (scope_key, window_start),
    CHECK (window_end > window_start),
    CHECK (requests_committed <= max_requests AND bytes_committed <= max_bytes)
);

CREATE TABLE budget_reservations (
    id uuid PRIMARY KEY,
    budget_id uuid NOT NULL REFERENCES resource_budgets(id),
    job_id uuid REFERENCES jobs(id),
    request_allowance bigint NOT NULL CHECK (request_allowance >= 0),
    byte_allowance bigint NOT NULL CHECK (byte_allowance >= 0),
    accounting text NOT NULL CHECK (accounting IN ('exact', 'conservative')),
    state text NOT NULL DEFAULT 'held' CHECK (state IN ('held', 'settled')),
    requests_used bigint CHECK (requests_used BETWEEN 0 AND request_allowance),
    bytes_used bigint CHECK (bytes_used BETWEEN 0 AND byte_allowance),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    settled_at timestamptz,
    CHECK (
        (state = 'settled' AND requests_used IS NOT NULL
            AND bytes_used IS NOT NULL AND settled_at IS NOT NULL)
        OR (state = 'held' AND requests_used IS NULL
            AND bytes_used IS NULL AND settled_at IS NULL)
    )
);
CREATE INDEX budget_reservations_budget_idx ON budget_reservations(budget_id);
CREATE INDEX budget_reservations_job_idx ON budget_reservations(job_id);

CREATE TABLE suppressions (
    id uuid PRIMARY KEY,
    scope text NOT NULL CHECK (scope IN ('business', 'account', 'campaign', 'domain', 'contact')),
    target_key text NOT NULL,
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    effective_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (scope, target_key),
    CHECK (
        (scope IN ('business', 'account', 'campaign') AND
            target_key ~ '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$')
        OR (scope = 'contact' AND target_key ~ '^[a-f0-9]{64}$')
        OR (scope = 'domain' AND target_key ~ '^[a-z0-9]+([.-][a-z0-9]+)*\.[a-z]{2,63}$')
    )
);
