-- current_schema() is pg_catalog inside a hardened lookup path, not the app schema.
-- Bind all action locks to the explicitly pinned application namespace instead.
DO $$
DECLARE f record; definition text; expected text:='hashtext(current_schema()||'':business-ancestry'')';
BEGIN
    IF EXISTS(WITH RECURSIVE ancestry(origin,id) AS (
        SELECT id,parent_id FROM businesses WHERE parent_id IS NOT NULL
        UNION SELECT a.origin,b.parent_id FROM ancestry a JOIN businesses b ON b.id=a.id
            WHERE b.parent_id IS NOT NULL
    ) SELECT 1 FROM ancestry WHERE origin=id) THEN
        RAISE EXCEPTION 'preexisting business account cycle requires explicit identity correction';
    END IF;
    FOR f IN SELECT p.oid,p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=current_schema() AND p.proname IN (
            'bizdar_suppress_command','bizdar_workflow_record','bizdar_record_export','bizdar_record_sales_event') LOOP
        definition:=pg_get_functiondef(f.oid);
        IF position(expected IN definition)=0 THEN
            RAISE EXCEPTION 'action writer lock definition drifted: %',f.proname;
        END IF;
        definition:=replace(definition,expected,'hashtext((current_schemas(false))[2]||'':business-ancestry'')');
        IF f.proname='bizdar_workflow_record' THEN
            IF position('OR (p_body->>''attempted_at'')::timestamptz>clock_timestamp()' IN definition)=0 THEN
                RAISE EXCEPTION 'attempt temporal guard definition drifted';
            END IF;
            definition:=replace(definition,'OR (p_body->>''attempted_at'')::timestamptz>clock_timestamp()',
                'OR (p_body->>''attempted_at'')::timestamptz>clock_timestamp() OR (p_body->>''attempted_at'')::timestamptz<review.reviewed_at');
        END IF;
        EXECUTE definition;
    END LOOP;
END;
$$;

-- Use the evidence packet's declared expiry; do not impose an unrelated cutoff-age cap.
DO $$
DECLARE definition text; old_rule text:='OR feature.cutoff_at<now_at-interval ''30 days''';
BEGIN
    definition:=pg_get_functiondef('bizdar_action_eligibility(uuid,uuid,uuid,uuid,uuid)'::regprocedure);
    IF position(old_rule IN definition)=0 THEN RAISE EXCEPTION 'eligibility freshness definition drifted'; END IF;
    EXECUTE replace(definition,old_rule,'');
END;
$$;
