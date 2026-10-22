-- Bounded current-identity reads keep unrelated sales/recovery audit history out
-- of the workbench's latest-check access path. Existing audit rows stay immutable.
CREATE INDEX audit_identity_checks_latest_idx ON audit_events(entity_id, recorded_at DESC, id DESC)
WHERE action='discovery.identity_checked';
