-- Current technical-audit lookups are separate from registry identity lookups.
CREATE INDEX audit_events_customer_path_latest
ON audit_events(entity_id, recorded_at DESC, id DESC)
WHERE action = 'discovery.site_audited';
