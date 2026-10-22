-- First delivery is immutable and never counted again on a later day. Current
-- evidence has a separate head, with every refresh recorded in the audit log.
CREATE TABLE daily_deliveries (
    id uuid PRIMARY KEY,
    business_id uuid NOT NULL UNIQUE REFERENCES businesses(id),
    account_id uuid NOT NULL UNIQUE REFERENCES businesses(id),
    domain text NOT NULL UNIQUE CHECK(length(domain) BETWEEN 1 AND 253),
    opportunity_id uuid NOT NULL REFERENCES opportunities(id),
    delivery_day date NOT NULL,
    ordinal integer NOT NULL CHECK(ordinal>0),
    delivered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    initial_snapshot jsonb NOT NULL CHECK(jsonb_typeof(initial_snapshot)='object'),
    UNIQUE(delivery_day,ordinal)
);
CREATE INDEX daily_deliveries_day_idx ON daily_deliveries(delivery_day,ordinal);
CREATE TRIGGER daily_deliveries_immutable BEFORE UPDATE OR DELETE ON daily_deliveries
FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER daily_deliveries_no_truncate BEFORE TRUNCATE ON daily_deliveries
FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();

CREATE TABLE daily_delivery_heads (
    delivery_id uuid PRIMARY KEY REFERENCES daily_deliveries(id),
    proof_id uuid NOT NULL REFERENCES audit_events(id),
    context jsonb NOT NULL CHECK(jsonb_typeof(context)='object'),
    summary jsonb NOT NULL CHECK(jsonb_typeof(summary)='object')
);
CREATE INDEX daily_delivery_heads_proof_idx ON daily_delivery_heads(proof_id);

CREATE FUNCTION bizdar_repair_proof_context(p_proof uuid) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER AS $$
DECLARE
    proof audit_events; identity_check audit_events; b businesses; r source_records;
    source source_registry; newest jsonb; site evidence_artifacts; root uuid; domain_name text;
    categories jsonb; reachable integer; digits text; phone_key text;
BEGIN
    SELECT * INTO proof FROM audit_events WHERE id=p_proof AND action='discovery.site_audited';
    IF NOT FOUND OR proof.payload->>'version' IS DISTINCT FROM 'customer-path-audit-v1'
        OR proof.payload->>'outcome' IS DISTINCT FROM 'confirmed_fault'
        OR coalesce((proof.payload->>'confirmed_faults')::integer,0)<1
        OR proof.payload->>'valid_until' IS NULL
        OR coalesce(proof.payload->>'result_ref','') !~ '^urn:sha256:[a-f0-9]{64}$'
        OR jsonb_typeof(proof.payload->'paths') IS DISTINCT FROM 'array'
        OR (proof.payload->>'valid_until')::timestamptz<=statement_timestamp()
        OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(proof.payload->'paths') p
            WHERE p->>'state'='http_reachable')
        OR proof.id IS DISTINCT FROM (SELECT id FROM audit_events
            WHERE action='discovery.site_audited' AND entity_id=proof.entity_id
            ORDER BY recorded_at DESC,id DESC LIMIT 1) THEN RETURN NULL; END IF;
    SELECT * INTO identity_check FROM audit_events WHERE action='discovery.identity_checked'
        AND entity_id=proof.entity_id ORDER BY recorded_at DESC,id DESC LIMIT 1;
    IF identity_check.payload->>'outcome' IS DISTINCT FROM 'verified'
        OR identity_check.payload->>'result_ref' IS DISTINCT FROM proof.payload->>'identity_ref'
        THEN RETURN NULL; END IF;
    SELECT * INTO b FROM businesses WHERE id=proof.entity_id;
    IF NOT FOUND OR b.operating_state IN ('closed','disputed')
        OR b.identity_revision IS DISTINCT FROM
            (identity_check.payload->>'business_identity_revision')::bigint THEN RETURN NULL; END IF;
    SELECT * INTO r FROM source_records WHERE id=(identity_check.payload->>'source_record_id')::uuid
        AND business_id=b.id;
    IF NOT FOUND OR r.fields->>'identity_state'='contradicted' THEN RETURN NULL; END IF;
    SELECT s.* INTO source FROM source_releases rel JOIN source_registry s ON s.id=rel.source_id
        WHERE rel.id=r.source_release_id;
    IF source.policy_status IS DISTINCT FROM 'allowed'
        OR source.policy_valid_until<=statement_timestamp() THEN RETURN NULL; END IF;
    SELECT newer.fields INTO newest FROM source_releases rel LEFT JOIN source_records newer
        ON newer.source_release_id=rel.id AND newer.business_id=b.id WHERE rel.source_id=source.id
        ORDER BY rel.captured_at DESC,rel.id DESC,newer.id DESC LIMIT 1;
    IF newest IS NULL OR newest->>'identity_state'='contradicted'
        OR newest->'normalized' IS DISTINCT FROM r.fields->'normalized' THEN RETURN NULL; END IF;
    SELECT * INTO site FROM evidence_artifacts
        WHERE id=(identity_check.payload->'identity'->>'site_artifact_id')::uuid;
    IF NOT FOUND OR site.expires_at IS NULL OR site.expires_at<=statement_timestamp()
        OR site.sha256 IS DISTINCT FROM identity_check.payload->'identity'->>'artifact_sha256'
        THEN RETURN NULL; END IF;
    domain_name:=lower(regexp_replace(split_part(split_part(
        identity_check.payload->'identity'->>'website_url','://',2),'/',1),'^www\.','','i'));
    IF domain_name IS NULL OR bizdar_is_suppressed(b.id,NULL,domain_name,NULL) THEN RETURN NULL; END IF;
    digits:=regexp_replace(r.fields->'normalized'->>'business_phone','[^0-9]','','g');
    IF b.country IN ('CA','US') THEN
        IF length(digits)=11 AND left(digits,1)='1' THEN digits:=substr(digits,2); END IF;
        IF length(digits)<>10 THEN RETURN NULL; END IF;
        phone_key:='NA:'||digits;
    ELSIF b.country='GB' THEN
        IF left(digits,2)='44' AND length(digits) IN (12,13) THEN digits:='0'||substr(digits,3); END IF;
        IF left(digits,1)<>'0' OR length(digits) NOT IN (10,11) THEN RETURN NULL; END IF;
        phone_key:='GB:'||digits;
    ELSIF b.country='AU' THEN
        IF left(digits,2)='61' AND length(digits)=11 THEN digits:='0'||substr(digits,3); END IF;
        IF left(digits,1)<>'0' OR length(digits)<>10 THEN RETURN NULL; END IF;
        phone_key:='AU:'||digits;
    ELSE RETURN NULL; END IF;
    IF phone_key IS NULL THEN RETURN NULL; END IF;
    phone_key:=encode(sha256(convert_to(phone_key,'UTF8')),'hex');
    WITH RECURSIVE ancestors(id,parent_id) AS (
        SELECT id,parent_id FROM businesses WHERE id=b.id
        UNION SELECT p.id,p.parent_id FROM businesses p JOIN ancestors a ON p.id=a.parent_id
    ) SELECT id INTO root FROM ancestors WHERE parent_id IS NULL;
    SELECT jsonb_agg(category ORDER BY category) INTO categories FROM (
        SELECT DISTINCT CASE WHEN p->'source_artifact_id'='null'::jsonb THEN 'home'
            WHEN p->>'label' ~* 'quote|estimate' THEN 'quote'
            WHEN p->>'label' ~* 'book|schedule|appointment|reservation' THEN 'booking'
            ELSE 'contact' END AS category
        FROM jsonb_array_elements(proof.payload->'paths') p WHERE p->>'state'='confirmed_not_found'
    ) categories;
    SELECT count(*) INTO reachable FROM jsonb_array_elements(proof.payload->'paths') p
        WHERE p->>'state'='http_reachable';
    RETURN jsonb_build_object('business_id',b.id,'account_id',root,'domain',domain_name,'phone_key',phone_key,
        'canonical_name',b.canonical_name,'country',b.country,'source_record_id',r.id,
        'source_fields',r.fields,'identity_revision',b.identity_revision,
        'identity_ref',identity_check.payload->>'result_ref','proof_id',proof.id,
        'proof_ref',proof.payload->>'result_ref','failed_categories',categories,
        'distinct_failed_endpoints',(proof.payload->>'confirmed_faults')::integer,
        'reachable_paths',reachable,'valid_until',to_char(least(
            (proof.payload->>'valid_until')::timestamptz,site.expires_at,
            coalesce(source.policy_valid_until,'infinity'::timestamptz)) AT TIME ZONE 'UTC',
            'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
EXCEPTION WHEN invalid_text_representation OR invalid_parameter_value OR datetime_field_overflow
    OR numeric_value_out_of_range THEN RETURN NULL;
END;
$$;

CREATE FUNCTION bizdar_daily_delivery_current(p_delivery uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER AS $$
    SELECT coalesce((h.context=bizdar_repair_proof_context(h.proof_id)
        AND h.context->>'account_id'=d.account_id::text AND h.context->>'domain'=d.domain),false)
    FROM daily_deliveries d JOIN daily_delivery_heads h ON h.delivery_id=d.id WHERE d.id=p_delivery;
$$;

CREATE FUNCTION bizdar_publish_daily_delivery(p_id uuid,p_proof uuid,p_context jsonb,p_summary jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    v_context jsonb; previous daily_deliveries; opportunity uuid; next_position integer;
    today date;
    current_count integer; event_payload jsonb; is_new boolean:=false; current_row boolean;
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
        IF previous.delivery_day<>today THEN RETURN jsonb_build_object('state','already_delivered',
            'delivery_id',previous.id,'new_delivery',false); END IF;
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
    SELECT count(*) INTO current_count FROM daily_deliveries d
        WHERE delivery_day=today AND bizdar_daily_delivery_current(d.id);
    current_row:=coalesce(bizdar_daily_delivery_current(previous.id),false);
    IF current_count>=3 AND NOT current_row THEN
        RETURN jsonb_build_object('state','daily_target_filled','new_delivery',false); END IF;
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
        WHERE n.nspname=schema_name AND p.proname IN ('bizdar_repair_proof_context',
            'bizdar_daily_delivery_current','bizdar_publish_daily_delivery') LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,schema_name);
    END LOOP;
END;
$$;
