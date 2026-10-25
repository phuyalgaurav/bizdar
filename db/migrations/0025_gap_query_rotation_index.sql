-- Bound per-batch rotation lookups to the active recipe/cohort and original day.
CREATE INDEX audit_gap_query_rotation_idx ON audit_events(
    (payload->>'version'), (payload->>'cohort_sha256'), recorded_at DESC, id DESC
) WHERE action='discovery.gap_query_checked';
