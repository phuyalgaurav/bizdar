-- Identity checks must use the latest acquired source view, including the case
-- where a previously imported business is absent from that view.
CREATE INDEX source_releases_identity_latest_idx ON source_releases(source_id,captured_at DESC,id DESC);
