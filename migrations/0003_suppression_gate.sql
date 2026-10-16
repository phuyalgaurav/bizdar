-- Eligibility is queried at use/export time, independent of historical ranking snapshots.
CREATE FUNCTION bizdar_is_suppressed(
    p_business uuid, p_campaign uuid DEFAULT NULL,
    p_domain text DEFAULT NULL, p_contact_hash text DEFAULT NULL
) RETURNS boolean LANGUAGE sql STABLE AS $$
    WITH RECURSIVE account_ids(id) AS (
        SELECT id FROM businesses WHERE id = p_business
        UNION
        SELECT b.parent_id FROM businesses b JOIN account_ids a ON b.id = a.id
        WHERE b.parent_id IS NOT NULL
    )
    SELECT EXISTS (
        SELECT 1 FROM suppressions s WHERE s.effective_at <= statement_timestamp() AND (
            (s.scope = 'business' AND s.target_key = p_business::text)
            OR (s.scope = 'account' AND s.target_key IN
                (SELECT id::text FROM account_ids))
            OR (s.scope = 'campaign' AND s.target_key = p_campaign::text)
            OR (s.scope = 'domain' AND s.target_key = lower(p_domain))
            OR (s.scope = 'contact' AND s.target_key = p_contact_hash)
        )
    );
$$;
