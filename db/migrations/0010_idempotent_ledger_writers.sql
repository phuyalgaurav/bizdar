ALTER TABLE sales_events ADD COLUMN reason text NOT NULL DEFAULT 'sales event recorded'
    CHECK (length(reason) BETWEEN 1 AND 500);
ALTER TABLE cost_events ADD COLUMN payload jsonb CHECK (jsonb_typeof(payload)='object');
ALTER TABLE cost_events ADD CONSTRAINT cost_recorded_finite CHECK (isfinite(recorded_at));

CREATE FUNCTION bizdar_record_sales_event(p_event jsonb,p_actor text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE event_id uuid; prior sales_events; details jsonb; saved uuid; reason text;
BEGIN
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

CREATE FUNCTION bizdar_record_cost_event(p_event jsonb,p_actor text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE event_id uuid; prior cost_events; saved uuid;
BEGIN
    IF jsonb_typeof(p_event) IS DISTINCT FROM 'object'
        OR p_event->>'schema_version' IS DISTINCT FROM '1.0' THEN
        RAISE EXCEPTION 'invalid cost event' USING ERRCODE='22023';
    END IF;
    event_id:=(p_event->>'event_id')::uuid;
    IF p_event->>'basis'='actual' AND
        ((p_event->>'recorded_at')::timestamptz < (p_event->>'event_at')::timestamptz
         OR (p_event->>'recorded_at')::timestamptz > clock_timestamp()) THEN
        RAISE EXCEPTION 'actual cost recording time is invalid' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM cost_events WHERE id=event_id;
    IF NOT FOUND THEN
        INSERT INTO cost_events(id,business_id,opportunity_id,campaign_id,cost_type,basis,event_at,
            recorded_at,amount,currency,operator_minutes,correction_of,actor,evidence_ref,reason,payload)
        VALUES (event_id,(p_event->>'business_id')::uuid,(p_event->>'opportunity_id')::uuid,
            (p_event->>'campaign_id')::uuid,p_event->>'cost_type',p_event->>'basis',
            (p_event->>'event_at')::timestamptz,(p_event->>'recorded_at')::timestamptz,
            (p_event->>'amount')::numeric,p_event->>'currency',(p_event->>'operator_minutes')::numeric,
            (p_event->>'correction_of')::uuid,p_actor,p_event->>'evidence_ref',p_event->>'reason',p_event)
        ON CONFLICT(id) DO NOTHING RETURNING id INTO saved;
        SELECT * INTO prior FROM cost_events WHERE id=event_id;
    END IF;
    IF prior.payload IS DISTINCT FROM p_event OR prior.actor IS DISTINCT FROM p_actor THEN
        RAISE EXCEPTION 'cost event ID reused with different inputs' USING ERRCODE='BZ001';
    END IF;
    RETURN event_id;
END;
$$;

CREATE OR REPLACE FUNCTION bizdar_validate_cost_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent cost_events; offer_currency text;
BEGIN
    IF NEW.basis='actual' AND NEW.event_at>clock_timestamp() THEN
        RAISE EXCEPTION 'actual cost cannot be in the future' USING ERRCODE='23514';
    END IF;
    IF NEW.correction_of IS NOT NULL THEN
        SELECT * INTO parent FROM cost_events WHERE id=NEW.correction_of;
        IF NOT FOUND OR (parent.business_id,parent.opportunity_id,parent.campaign_id,
                parent.cost_type,parent.basis)
            IS DISTINCT FROM (NEW.business_id,NEW.opportunity_id,NEW.campaign_id,
                NEW.cost_type,NEW.basis) THEN
            RAISE EXCEPTION 'cost correction must retain context, currency and estimate/actual basis'
                USING ERRCODE='23514';
        END IF;
        IF parent.currency IS DISTINCT FROM NEW.currency AND NOT
            (parent.currency IS NULL AND parent.amount IS NULL
             AND parent.cost_type='operator_time' AND NEW.currency IS NOT NULL) THEN
            RAISE EXCEPTION 'cost correction cannot change a known currency' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

-- Every new definer is private and pinned at creation, before any runtime grants.
DO $$
DECLARE target regprocedure;
BEGIN
    FOREACH target IN ARRAY ARRAY['bizdar_record_sales_event(jsonb,text)'::regprocedure,
        'bizdar_record_cost_event(jsonb,text)'::regprocedure] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,current_schema());
    END LOOP;
END;
$$;
