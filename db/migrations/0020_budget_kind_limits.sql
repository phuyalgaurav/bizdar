-- Add per-kind ceilings to the existing shared budget. Held/uncertain transfers
-- remain charged; only a verified zero-request settlement refunds a call.
ALTER TABLE resource_budgets ADD COLUMN kind_limits jsonb NOT NULL DEFAULT '{}'
    CHECK(jsonb_typeof(kind_limits)='object');
ALTER TABLE resource_budgets ADD COLUMN kind_committed jsonb NOT NULL DEFAULT '{}'
    CHECK(jsonb_typeof(kind_committed)='object');

CREATE FUNCTION bizdar_budget_kind(p_extensions jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_extensions->>'acquisition.kind'
        WHEN 'metasearch' THEN 'search'
        WHEN 'business_html' THEN 'html'
        WHEN 'catalog_metadata' THEN 'catalog'
        WHEN 'catalog_rdf_metadata' THEN 'catalog'
        ELSE NULL END;
$$;

UPDATE resource_budgets b SET kind_committed=counts.value FROM (
    SELECT budget_id,jsonb_object_agg(kind,calls) AS value FROM (
        SELECT budget_id,bizdar_budget_kind(extensions) AS kind,count(*) AS calls
        FROM budget_reservations WHERE request_allowance>0
            AND (state='held' OR requests_used>0)
            AND bizdar_budget_kind(extensions) IS NOT NULL
        GROUP BY budget_id,bizdar_budget_kind(extensions)
    ) grouped GROUP BY budget_id
) counts WHERE counts.budget_id=b.id;

CREATE FUNCTION bizdar_guard_budget_kind() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE budget resource_budgets; kind text; used bigint; ceiling bigint; delta integer;
BEGIN
    kind:=bizdar_budget_kind(NEW.extensions);
    IF kind IS NULL OR NEW.request_allowance=0 THEN RETURN NEW; END IF;
    IF TG_OP='INSERT' THEN delta:=1;
    ELSIF OLD.state='held' AND NEW.state='settled' AND NEW.requests_used=0 THEN delta:=-1;
    ELSE RETURN NEW; END IF;
    -- Reserve/settle already lock this row first; use the same lock order.
    SELECT * INTO budget FROM resource_budgets WHERE id=NEW.budget_id FOR UPDATE;
    used:=coalesce((budget.kind_committed->>kind)::bigint,0);
    ceiling:=(budget.kind_limits->>kind)::bigint;
    IF ceiling IS NOT NULL AND delta>0 AND used+delta>ceiling THEN
        RAISE EXCEPTION 'daily % call ceiling exhausted',kind USING ERRCODE='P0001'; END IF;
    IF used+delta<0 THEN
        RAISE EXCEPTION 'resource kind accounting underflow' USING ERRCODE='23514'; END IF;
    UPDATE resource_budgets SET kind_committed=jsonb_set(kind_committed,ARRAY[kind],
        to_jsonb(used+delta),true) WHERE id=NEW.budget_id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER budget_reservations_kind_admission BEFORE INSERT ON budget_reservations
FOR EACH ROW EXECUTE FUNCTION bizdar_guard_budget_kind();
CREATE TRIGGER budget_reservations_kind_settlement BEFORE UPDATE ON budget_reservations
FOR EACH ROW EXECUTE FUNCTION bizdar_guard_budget_kind();

DO $$
DECLARE target regprocedure; schema_name text:=current_schema();
BEGIN
    FOR target IN SELECT p.oid::regprocedure FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=schema_name AND p.proname IN ('bizdar_budget_kind','bizdar_guard_budget_kind') LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,schema_name);
    END LOOP;
END;
$$;
