-- The registered-business publication change must retain migration 0014's
-- declared-evidence expiry rule for existing verified-site predictions.
DO $$
DECLARE definition text; old_rule text:='OR feature.cutoff_at<now_at-interval ''30 days''';
BEGIN
    definition:=pg_get_functiondef('bizdar_action_eligibility(uuid,uuid,uuid,uuid,uuid)'::regprocedure);
    IF position(old_rule IN definition)=0 THEN
        RAISE EXCEPTION 'eligibility freshness definition drifted';
    END IF;
    EXECUTE replace(definition,old_rule,'');
END;
$$;
