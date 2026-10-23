-- Continuous opportunity publication: retain first-discovery history, refresh current proof,
-- and remove the former three-per-day result cap. Resource budgets are unchanged.

CREATE OR REPLACE FUNCTION bizdar_publish_daily_delivery(p_id uuid,p_proof uuid,p_context jsonb,p_summary jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    v_context jsonb; previous daily_deliveries; opportunity uuid; next_position integer;
    today date;
    event_payload jsonb; is_new boolean:=false;
BEGIN
    IF p_id IS NULL OR p_proof IS NULL OR jsonb_typeof(p_context) IS DISTINCT FROM 'object'
        OR jsonb_typeof(p_summary) IS DISTINCT FROM 'object'
        OR p_summary->>'policy_version' IS DISTINCT FROM 'measured-repair-qualification-v1'
        OR p_summary->>'service' IS DISTINCT FROM 'website_repair'
        OR p_summary->>'intent' IS DISTINCT FROM 'unknown'
        OR p_summary->'purchase_probability' IS DISTINCT FROM 'null'::jsonb
        OR p_summary->>'proof_ref' IS DISTINCT FROM p_context->>'proof_ref'
        OR p_summary->>'proof_id' IS DISTINCT FROM p_proof::text
        OR p_summary->>'business_id' IS DISTINCT FROM p_context->>'business_id'
        OR jsonb_typeof(p_summary->'sort_reasons') IS DISTINCT FROM 'array'
        OR jsonb_array_length(p_summary->'sort_reasons')<1 THEN
        RAISE EXCEPTION 'invalid measured delivery input' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(
        (SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE c.oid='businesses'::regclass)||':business-ancestry'));
    PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(
        (SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE c.oid='daily_deliveries'::regclass)||':daily-delivery'));
    today:=(clock_timestamp() AT TIME ZONE 'Asia/Kathmandu')::date;
    PERFORM r.id FROM source_records r JOIN source_releases rel ON rel.id=r.source_release_id
        JOIN source_registry s ON s.id=rel.source_id
        WHERE r.id=(p_context->>'source_record_id')::uuid FOR SHARE OF r,s;
    PERFORM id FROM businesses WHERE id=(p_context->>'business_id')::uuid FOR SHARE;
    v_context:=bizdar_repair_proof_context(p_proof);
    IF v_context IS NULL OR v_context IS DISTINCT FROM p_context THEN
        RAISE EXCEPTION 'delivery evidence is no longer current' USING ERRCODE='22023'; END IF;
    IF p_summary->'failed_categories' IS DISTINCT FROM v_context->'failed_categories'
        OR p_summary->'distinct_failed_endpoints' IS DISTINCT FROM v_context->'distinct_failed_endpoints'
        OR p_summary->'reachable_paths' IS DISTINCT FROM v_context->'reachable_paths' THEN
        RAISE EXCEPTION 'delivery indicators differ from observed proof' USING ERRCODE='22023'; END IF;
    SELECT * INTO previous FROM daily_deliveries WHERE business_id=(v_context->>'business_id')::uuid;
    IF EXISTS(SELECT 1 FROM daily_deliveries d JOIN daily_delivery_heads h ON h.delivery_id=d.id
        WHERE d.id IS DISTINCT FROM previous.id AND (
            h.context->>'phone_key'=v_context->>'phone_key'
            OR d.initial_snapshot->'context'->>'phone_key'=v_context->>'phone_key')) THEN
        RETURN jsonb_build_object('state','business_phone_already_delivered','new_delivery',false);
    END IF;
    IF previous.id IS NOT NULL THEN
        IF previous.domain<>v_context->>'domain' OR previous.account_id::text<>v_context->>'account_id'
            THEN RAISE EXCEPTION 'delivery account/domain changed' USING ERRCODE='22023'; END IF;
        IF EXISTS(SELECT 1 FROM daily_delivery_heads WHERE delivery_id=previous.id
            AND proof_id=p_proof AND daily_delivery_heads.context=p_context
            AND summary=p_summary) THEN
            RETURN jsonb_build_object('state','unchanged','delivery_id',previous.id,'new_delivery',false);
        END IF;
    ELSE
        IF EXISTS(SELECT 1 FROM daily_deliveries WHERE domain=v_context->>'domain'
            OR account_id=(v_context->>'account_id')::uuid) OR EXISTS(
            SELECT 1 FROM daily_deliveries d JOIN daily_delivery_heads h ON h.delivery_id=d.id
            WHERE h.context->>'phone_key'=v_context->>'phone_key'
                OR d.initial_snapshot->'context'->>'phone_key'=v_context->>'phone_key') OR EXISTS(
            WITH RECURSIVE delivered_accounts(id,parent_id) AS (
                SELECT b.id,b.parent_id FROM businesses b JOIN daily_deliveries d ON d.business_id=b.id
                UNION SELECT b.id,b.parent_id FROM businesses b JOIN delivered_accounts a ON b.id=a.parent_id
            ) SELECT 1 FROM delivered_accounts WHERE id=(v_context->>'account_id')::uuid
                AND parent_id IS NULL) THEN
            RETURN jsonb_build_object('state','account_or_domain_already_delivered','new_delivery',false);
        END IF;
    END IF;
    IF previous.id IS NULL THEN
        INSERT INTO opportunities(id,business_id,service) VALUES
            (gen_random_uuid(),(v_context->>'business_id')::uuid,'website_repair')
            ON CONFLICT(business_id,location_id,service) WHERE state='active' DO NOTHING;
        SELECT id INTO opportunity FROM opportunities
            WHERE business_id=(v_context->>'business_id')::uuid AND location_id IS NULL
            AND service='website_repair' AND state='active';
        SELECT coalesce(max(ordinal),0)+1 INTO next_position FROM daily_deliveries WHERE delivery_day=today;
        INSERT INTO daily_deliveries(id,business_id,account_id,domain,opportunity_id,delivery_day,
            ordinal,initial_snapshot) VALUES(p_id,(v_context->>'business_id')::uuid,
            (v_context->>'account_id')::uuid,v_context->>'domain',opportunity,today,next_position,
            jsonb_build_object('context',v_context,'summary',p_summary));
        previous.id:=p_id; is_new:=true;
    END IF;
    INSERT INTO daily_delivery_heads(delivery_id,proof_id,context,summary)
        VALUES(previous.id,p_proof,v_context,p_summary) ON CONFLICT(delivery_id) DO UPDATE
        SET proof_id=EXCLUDED.proof_id,context=EXCLUDED.context,summary=EXCLUDED.summary;
    event_payload:=jsonb_build_object('delivery_id',previous.id,'context',v_context,'summary',p_summary,
        'new_delivery',is_new);
    INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason)
        VALUES('daily_delivery','discovery.daily_delivery_updated',previous.id,event_payload,
        encode(sha256(convert_to(event_payload::text,'UTF8')),'hex'),
        'Current measured repair prospect; buying intent and contact permission remain unknown');
    RETURN jsonb_build_object('state',CASE WHEN is_new THEN 'delivered' ELSE 'refreshed' END,
        'delivery_id',previous.id,'new_delivery',is_new);
END;
$$;

DO $$
DECLARE target regprocedure; schema_name text:=current_schema();
BEGIN
    FOR target IN SELECT p.oid::regprocedure FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=schema_name AND p.proname='bizdar_publish_daily_delivery' LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,schema_name);
    END LOOP;
END;
$$;
