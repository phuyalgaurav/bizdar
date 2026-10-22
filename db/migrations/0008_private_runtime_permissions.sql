-- Runtime entrypoints execute as their owner, with a fixed trusted lookup path.
-- Only the application namespace is affected; unrelated extensions/functions are untouched.
DO $$
DECLARE app_schema text := current_schema(); f record;
BEGIN
    EXECUTE format('REVOKE CREATE ON SCHEMA %I FROM PUBLIC', app_schema);
    FOR f IN SELECT p.oid::regprocedure AS signature, p.proname FROM pg_proc p
        JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=app_schema AND p.proname LIKE 'bizdar\_%' ESCAPE '\'
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f.signature);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog, %I, pg_temp',
            f.signature, app_schema);
        IF f.proname IN ('bizdar_enqueue_job','bizdar_claim_job','bizdar_heartbeat_job',
            'bizdar_finish_job','bizdar_fail_job','bizdar_reap_jobs',
            'bizdar_reserve_budget','bizdar_settle_budget','bizdar_publish_rank') THEN
            EXECUTE format('ALTER FUNCTION %s SECURITY DEFINER', f.signature);
        END IF;
    END LOOP;
END;
$$;
