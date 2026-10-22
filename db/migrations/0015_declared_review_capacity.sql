-- Optional operator-declared weekly limits. Existing campaigns remain explicitly unplanned.
CREATE INDEX opportunity_reviews_campaign_business_order_idx
    ON opportunity_reviews(campaign_id,business_id,reviewed_at DESC,id DESC);
CREATE INDEX outreach_attempts_review_idx ON outreach_attempts(review_id);
CREATE FUNCTION bizdar_valid_capacity_plan(p jsonb) RETURNS boolean
LANGUAGE plpgsql AS $$
DECLARE key text; start_at timestamptz; end_at timestamptz;
BEGIN
    IF jsonb_typeof(p) IS DISTINCT FROM 'object' OR
        (SELECT count(*) FROM jsonb_object_keys(p))<>5 THEN RETURN false; END IF;
    FOREACH key IN ARRAY ARRAY['sales_hours','delivery_hours'] LOOP
        IF jsonb_typeof(p->key) IS DISTINCT FROM 'string' OR
            p->>key !~ '^(0|[1-9][0-9]{0,5})(\.[0-9]{1,3})?$' THEN RETURN false; END IF;
    END LOOP;
    IF jsonb_typeof(p->'reviewed_backlog_limit') IS DISTINCT FROM 'number'
        OR p->>'reviewed_backlog_limit' !~ '^(0|[1-9][0-9]{0,5})$'
        OR (p->>'reviewed_backlog_limit')::integer>100000 THEN RETURN false; END IF;
    FOREACH key IN ARRAY ARRAY['period_start','period_end'] LOOP
        IF jsonb_typeof(p->key) IS DISTINCT FROM 'string' OR
            p->>key !~ '(Z|[+-][0-9]{2}:[0-9]{2})$' THEN RETURN false; END IF;
    END LOOP;
    start_at:=(p->>'period_start')::timestamptz;
    end_at:=(p->>'period_end')::timestamptz;
    RETURN isfinite(start_at) AND isfinite(end_at) AND extract(epoch FROM end_at-start_at)=604800;
EXCEPTION WHEN data_exception THEN RETURN false;
END;
$$;
CREATE FUNCTION bizdar_validate_campaign_capacity() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE plan jsonb:=NEW.payload->'extensions'->'bizdar.campaign_capacity';
BEGIN
    IF plan IS NOT NULL AND NOT bizdar_valid_capacity_plan(plan) THEN
        RAISE EXCEPTION 'invalid declared campaign capacity' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER campaigns_capacity_validate BEFORE INSERT OR UPDATE OF payload ON campaigns
    FOR EACH ROW EXECUTE FUNCTION bizdar_validate_campaign_capacity();

CREATE FUNCTION bizdar_review_capacity(p_campaign uuid,p_business uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE plan jsonb; start_at timestamptz; end_at timestamptz; backlog bigint;
    sales_minutes numeric; unknown_effort bigint; pending_business boolean; reason text;
BEGIN
    SELECT payload->'extensions'->'bizdar.campaign_capacity' INTO plan FROM campaigns WHERE id=p_campaign;
    IF plan IS NULL THEN
        RETURN jsonb_build_object('declared',false,'new_review_allowed',true,'reason','capacity_unplanned');
    END IF;
    IF NOT bizdar_valid_capacity_plan(plan) THEN
        RETURN jsonb_build_object('declared',true,'new_review_allowed',false,'reason','invalid_capacity_plan');
    END IF;
    start_at:=(plan->>'period_start')::timestamptz;
    end_at:=(plan->>'period_end')::timestamptz;
    SELECT count(*),coalesce(bool_or(r.business_id=p_business),false) INTO backlog,pending_business
        FROM (SELECT DISTINCT ON (business_id) id,business_id FROM opportunity_reviews
            WHERE campaign_id=p_campaign ORDER BY business_id,reviewed_at DESC,id DESC) r
        WHERE NOT EXISTS(SELECT 1 FROM outreach_attempts a WHERE a.review_id=r.id);
    SELECT coalesce(sum(e.operator_minutes) FILTER (WHERE e.cost_type='sales' OR
            (e.cost_type='operator_time' AND h.payload->'extensions'->'bizdar.effort'->>'activity'='sales')),0),
        count(*) FILTER (WHERE (e.cost_type='sales' AND e.operator_minutes IS NULL) OR
            (e.cost_type='operator_time' AND e.operator_minutes>0 AND
                coalesce(h.payload->'extensions'->'bizdar.effort'->>'activity','') NOT IN ('sales','delivery')))
        INTO sales_minutes,unknown_effort FROM current_cost_events e JOIN cost_events h ON h.id=e.id
            WHERE e.campaign_id=p_campaign AND e.basis='actual' AND e.event_at>=start_at AND e.event_at<end_at;
    IF clock_timestamp()<start_at OR clock_timestamp()>=end_at THEN reason:='capacity_window_inactive';
    ELSIF unknown_effort>0 THEN reason:='capacity_effort_unallocated';
    ELSIF sales_minutes>=(plan->>'sales_hours')::numeric*60 THEN reason:='sales_hours_exhausted';
    ELSIF backlog>=(plan->>'reviewed_backlog_limit')::integer AND NOT pending_business THEN reason:='review_backlog_full';
    ELSE reason:='capacity_available'; END IF;
    RETURN jsonb_build_object('declared',true,'plan',plan,'new_review_allowed',reason='capacity_available',
        'reason',reason,'pending_reviewed_businesses',backlog,'recorded_sales_minutes',sales_minutes::text,
        'unallocated_effort_records',unknown_effort,'delivery_capacity_known',false);
END;
$$;
CREATE FUNCTION bizdar_enforce_review_capacity() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE capacity jsonb;
BEGIN
    -- Serialize the count+insert without upgrading the eligibility function's campaign row locks.
    PERFORM pg_advisory_xact_lock(hashtextextended(TG_TABLE_SCHEMA||':review-capacity:'||NEW.campaign_id::text,0));
    capacity:=bizdar_review_capacity(NEW.campaign_id,NEW.business_id);
    IF NOT (capacity->>'new_review_allowed')::boolean THEN
        RAISE EXCEPTION 'new review held by declared capacity' USING ERRCODE='BZ003';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER opportunity_reviews_capacity BEFORE INSERT ON opportunity_reviews
    FOR EACH ROW EXECUTE FUNCTION bizdar_enforce_review_capacity();
DO $$
DECLARE target regprocedure;
BEGIN
    FOR target IN SELECT p.oid::regprocedure FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=current_schema() AND p.proname IN
        ('bizdar_valid_capacity_plan','bizdar_validate_campaign_capacity','bizdar_review_capacity','bizdar_enforce_review_capacity') LOOP
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,current_schema());
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
    END LOOP;
END;
$$;
