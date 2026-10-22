CREATE TABLE reviewed_exports (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES ranking_runs(id),
    review_ids uuid[] NOT NULL CHECK(cardinality(review_ids) BETWEEN 1 AND 200),
    preview_sha256 text NOT NULL CHECK(preview_sha256 ~ '^[a-f0-9]{64}$'),
    actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 100),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    row_count integer NOT NULL CHECK(row_count BETWEEN 0 AND 200)
);
CREATE INDEX reviewed_exports_run_idx ON reviewed_exports(run_id);
CREATE TRIGGER reviewed_exports_immutable BEFORE UPDATE OR DELETE ON reviewed_exports
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER reviewed_exports_no_truncate BEFORE TRUNCATE ON reviewed_exports
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE FUNCTION bizdar_export_preview(p_run uuid,p_reviews uuid[]) RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE
    run ranking_runs; review opportunity_reviews; route contact_routes; business businesses; policy_id uuid;
    offer offer_versions; source source_registry; row_data jsonb; eligibility jsonb; rank integer;
    rows jsonb:='[]'; excluded jsonb:='[]'; reasons jsonb; body jsonb; item uuid; seen uuid[]:='{}';
BEGIN
    IF cardinality(p_reviews) NOT BETWEEN 1 AND 200 OR cardinality(p_reviews) IS NULL
        OR cardinality(p_reviews)<>(SELECT count(DISTINCT x) FROM unnest(p_reviews) x) THEN
        RAISE EXCEPTION 'export requires 1 to 200 distinct review IDs' USING ERRCODE='22023';
    END IF;
    SELECT * INTO run FROM ranking_runs WHERE id=p_run AND status='published';
    IF NOT FOUND THEN RAISE EXCEPTION 'published export run not found' USING ERRCODE='23503'; END IF;
    FOR item IN SELECT i.id FROM unnest(p_reviews) i(id)
        LEFT JOIN opportunity_reviews r ON r.id=i.id
        LEFT JOIN ranking_entries e ON e.run_id=p_run AND e.business_id=r.business_id
            AND e.opportunity_id=r.opportunity_id AND e.prediction_id=r.prediction_id
        ORDER BY e.rank_position NULLS LAST,i.id LOOP
        SELECT * INTO review FROM opportunity_reviews WHERE id=item;
        reasons:='[]';
        SELECT rank_position INTO rank FROM ranking_entries WHERE run_id=p_run
            AND business_id=review.business_id AND opportunity_id=review.opportunity_id AND prediction_id=review.prediction_id;
        IF review.id IS NULL OR review.campaign_id IS DISTINCT FROM run.campaign_id OR rank IS NULL THEN
            reasons:=reasons||'"review_not_in_saved_cohort"'::jsonb;
        ELSE
            eligibility:=bizdar_action_eligibility(review.business_id,review.opportunity_id,review.campaign_id,
                review.contact_route_id,review.prediction_id);
            reasons:=eligibility->'reasons';
            SELECT h.policy_id INTO policy_id FROM campaign_policy_heads h WHERE h.campaign_id=run.campaign_id;
            IF policy_id IS DISTINCT FROM review.policy_id OR NOT EXISTS (
                SELECT 1 FROM campaigns WHERE id=run.campaign_id AND offer_id=review.offer_id
            ) THEN reasons:=reasons||'"review_no_longer_current"'::jsonb; END IF;
            IF review.business_id=ANY(seen) THEN reasons:=reasons||'"duplicate_business"'::jsonb; END IF;
        END IF;
        IF jsonb_array_length(reasons)>0 THEN
            excluded:=excluded||jsonb_build_array(jsonb_build_object('review_id',item,'reasons',reasons));
        ELSE
            SELECT * INTO route FROM contact_routes WHERE id=review.contact_route_id;
            SELECT * INTO business FROM businesses WHERE id=review.business_id;
            SELECT * INTO offer FROM offer_versions WHERE id=review.offer_id;
            SELECT s.* INTO source FROM source_records r JOIN source_releases release ON release.id=r.source_release_id
                JOIN source_registry s ON s.id=release.source_id WHERE r.id=route.source_record_id;
            row_data:=jsonb_build_object('review_id',review.id,'rank_position',rank,'business_id',business.id,
                'business',business.canonical_name,'country',business.country,'opportunity_id',review.opportunity_id,
                'prediction_id',review.prediction_id,'channel',route.channel,'target',route.target,
                'official_domain',route.official_domain,'language',route.language,'offer',offer.label,
                'quoted_amount',offer.quoted_amount::text,'currency',offer.currency,'maturity',run.maturity,
                'source',source.name,'source_url',source.base_url,'source_policy_rule',source.policy_rule,
                'license_evidence_ref',source.license_evidence_ref,'evidence_ref',review.evidence_ref,
                'policy_id',policy_id,'identity_revision',business.identity_revision);
            rows:=rows||jsonb_build_array(row_data);
            seen:=array_append(seen,business.id);
        END IF;
    END LOOP;
    body:=jsonb_build_object('run_id',run.id,'campaign_id',run.campaign_id,'mode',run.mode,
        'maturity',run.maturity,'rows',rows,'excluded',excluded);
    RETURN body||jsonb_build_object('fingerprint',encode(sha256(convert_to(body::text,'UTF8')),'hex'));
END;
$$;
CREATE FUNCTION bizdar_record_export(p_id uuid,p_run uuid,p_reviews uuid[],p_preview_sha256 text,p_actor text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE prior reviewed_exports; body jsonb; audit_body jsonb;
BEGIN
    IF p_id IS NULL OR p_actor IS NULL OR length(btrim(p_actor)) NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'export requires an operator and idempotency key' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(p_id::text,2));
    PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(current_schema()||':business-ancestry'));
    SELECT * INTO prior FROM reviewed_exports WHERE id=p_id;
    IF FOUND AND (prior.run_id,prior.review_ids,prior.preview_sha256,prior.actor)
        IS DISTINCT FROM (p_run,p_reviews,p_preview_sha256,p_actor) THEN
        RAISE EXCEPTION 'export ID reused with different inputs' USING ERRCODE='BZ001';
    END IF;
    body:=bizdar_export_preview(p_run,p_reviews);
    IF body->>'fingerprint' IS DISTINCT FROM p_preview_sha256 THEN
        RAISE EXCEPTION 'eligibility or export content changed; review again' USING ERRCODE='BZ003';
    END IF;
    IF prior.id IS NULL THEN
        INSERT INTO reviewed_exports(id,run_id,review_ids,preview_sha256,actor,row_count)
            VALUES(p_id,p_run,p_reviews,p_preview_sha256,p_actor,jsonb_array_length(body->'rows'));
        audit_body:=jsonb_build_object('export_id',p_id,'run_id',p_run,'review_ids',p_reviews,
            'preview_sha256',p_preview_sha256,'row_count',jsonb_array_length(body->'rows'));
        INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason)
            VALUES(p_actor,'export.reviewed',p_id,audit_body,
                encode(sha256(convert_to(audit_body::text,'UTF8')),'hex'),'operator reviewed current eligible rows');
    END IF;
    RETURN body;
END;
$$;
-- Opt-outs recorded as sales events serialize with review/attempt/export operations too.
CREATE OR REPLACE FUNCTION bizdar_record_sales_event(p_event jsonb,p_actor text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE event_id uuid; prior sales_events; details jsonb; saved uuid; reason text;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(current_schema()||':business-ancestry'));
    IF jsonb_typeof(p_event) IS DISTINCT FROM 'object'
        OR p_event->>'schema_version' IS DISTINCT FROM '1.0' THEN
        RAISE EXCEPTION 'invalid sales event' USING ERRCODE='22023';
    END IF;
    event_id:=(p_event->>'event_id')::uuid;
    details:=coalesce(p_event->'extensions'->'bizdar.sales','{}'::jsonb);
    IF jsonb_typeof(details) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'invalid sales metadata' USING ERRCODE='22023';
    END IF;
    reason:=coalesce(details->>'reason','sales event recorded');
    IF p_event->>'correction_of' IS NOT NULL AND
        coalesce(length(details->>'reason'),0) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'corrections require a retained reason' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM sales_events WHERE id=event_id;
    IF NOT FOUND THEN
        INSERT INTO sales_events(id,business_id,opportunity_id,attempt_id,event_type,event_at,
            recorded_at,amount,currency,payment_kind,refund_of,correction_of,actor,evidence_ref,payload,reason)
        VALUES (event_id,(p_event->>'business_id')::uuid,(p_event->>'opportunity_id')::uuid,
            (p_event->>'attempt_id')::uuid,p_event->>'event_type',(p_event->>'event_at')::timestamptz,
            (p_event->>'recorded_at')::timestamptz,(p_event->>'amount')::numeric,p_event->>'currency',
            details->>'payment_kind',(details->>'refund_of')::uuid,(p_event->>'correction_of')::uuid,
            p_actor,p_event->>'evidence_ref',p_event,reason)
        ON CONFLICT(id) DO NOTHING RETURNING id INTO saved;
        SELECT * INTO prior FROM sales_events WHERE id=event_id;
    END IF;
    IF prior.payload IS DISTINCT FROM p_event OR prior.actor IS DISTINCT FROM p_actor THEN
        RAISE EXCEPTION 'sales event ID reused with different inputs' USING ERRCODE='BZ001';
    END IF;
    IF prior.event_type='opt_out' THEN
        -- Event replay/restoration cannot silently clear a retained opt-out.
        INSERT INTO suppressions(id,scope,target_key,reason,effective_at)
            VALUES (event_id,'business',prior.business_id::text,reason,prior.event_at)
            ON CONFLICT(scope,target_key) DO UPDATE
                SET effective_at=least(suppressions.effective_at,EXCLUDED.effective_at);
    END IF;
    RETURN event_id;
END;
$$;


DO $$
DECLARE target regprocedure;
BEGIN
    FOREACH target IN ARRAY ARRAY['bizdar_export_preview(uuid,uuid[])'::regprocedure,
        'bizdar_record_export(uuid,uuid,uuid[],text,text)'::regprocedure,
        'bizdar_record_sales_event(jsonb,text)'::regprocedure] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,current_schema());
    END LOOP;
END;
$$;
