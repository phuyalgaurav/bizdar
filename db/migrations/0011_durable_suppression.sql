ALTER TABLE businesses ADD COLUMN identity_revision bigint NOT NULL DEFAULT 1 CHECK(identity_revision>0);
ALTER TABLE suppressions ADD COLUMN inherited_from uuid REFERENCES suppressions(id);
ALTER TABLE suppressions DROP CONSTRAINT suppressions_check;
ALTER TABLE suppressions ADD CONSTRAINT suppression_target_format CHECK (
    length(target_key) BETWEEN 1 AND 253 AND (
        (scope IN ('business','account','campaign') AND target_key ~
            '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$')
        OR (scope='contact' AND target_key ~ '^[a-f0-9]{64}$')
        OR (scope='domain' AND target_key ~
            '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\.[a-z]([a-z0-9-]{0,61}[a-z0-9])?$')
    )
);

CREATE OR REPLACE FUNCTION bizdar_is_suppressed(
    p_business uuid,p_campaign uuid DEFAULT NULL,p_domain text DEFAULT NULL,p_contact_hash text DEFAULT NULL
) RETURNS boolean LANGUAGE sql STABLE AS $$
    WITH RECURSIVE account_ids(id) AS (
        SELECT id FROM businesses WHERE id=p_business
        UNION SELECT b.parent_id FROM businesses b JOIN account_ids a ON b.id=a.id WHERE b.parent_id IS NOT NULL
    ), domain_context(value) AS (SELECT lower(rtrim(p_domain,'.')))
    SELECT EXISTS(SELECT 1 FROM suppressions s CROSS JOIN domain_context d
        WHERE s.effective_at<=statement_timestamp() AND (
            (s.scope='business' AND s.target_key=p_business::text)
            OR (s.scope='account' AND s.target_key IN (SELECT id::text FROM account_ids))
            OR (s.scope='campaign' AND s.target_key=p_campaign::text)
            OR (s.scope='contact' AND s.target_key=p_contact_hash)
            OR (s.scope='domain' AND (d.value=s.target_key
                OR right(d.value,length(s.target_key)+1)='.'||s.target_key))
        ));
$$;

CREATE FUNCTION bizdar_inherit_account_suppression(p_business uuid) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO suppressions(id,scope,target_key,reason,effective_at,inherited_from)
    WITH RECURSIVE ancestors(id) AS (
        SELECT id FROM businesses WHERE id=p_business
        UNION SELECT b.parent_id FROM businesses b JOIN ancestors a ON b.id=a.id WHERE b.parent_id IS NOT NULL
    )
    SELECT gen_random_uuid(),'business',p_business::text,'Retained inherited account opt-out',s.effective_at,s.id
    FROM suppressions s WHERE s.scope='account' AND s.target_key IN (SELECT id::text FROM ancestors)
    ORDER BY s.effective_at,s.id LIMIT 1
    ON CONFLICT(scope,target_key) DO UPDATE
        SET effective_at=least(suppressions.effective_at,EXCLUDED.effective_at);
END;
$$;
CREATE FUNCTION bizdar_propagate_account_suppression() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE child uuid;
BEGIN
    IF NEW.scope='account' THEN
        FOR child IN WITH RECURSIVE descendants(id) AS (
            SELECT id FROM businesses WHERE id=NEW.target_key::uuid
            UNION SELECT b.id FROM businesses b JOIN descendants d ON b.parent_id=d.id
        ) SELECT id FROM descendants LOOP
            PERFORM bizdar_inherit_account_suppression(child);
        END LOOP;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER suppressions_account_inheritance AFTER INSERT OR UPDATE ON suppressions
    FOR EACH ROW EXECUTE FUNCTION bizdar_propagate_account_suppression();

CREATE FUNCTION bizdar_guard_business_identity() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE descendant uuid;
BEGIN
    IF TG_OP='UPDATE' AND (NEW.id IS DISTINCT FROM OLD.id OR NEW.created_at IS DISTINCT FROM OLD.created_at) THEN
        RAISE EXCEPTION 'business identity and creation time are stable' USING ERRCODE='23514';
    END IF;
    IF TG_OP='INSERT' THEN NEW.identity_revision:=1;
    ELSE NEW.identity_revision:=OLD.identity_revision;
    END IF;
    IF TG_OP='INSERT' OR NEW.parent_id IS DISTINCT FROM OLD.parent_id THEN
        PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(TG_TABLE_SCHEMA||':business-ancestry'));
        IF EXISTS(WITH RECURSIVE ancestors(id) AS (
            SELECT NEW.parent_id WHERE NEW.parent_id IS NOT NULL
            UNION SELECT b.parent_id FROM businesses b JOIN ancestors a ON b.id=a.id WHERE b.parent_id IS NOT NULL
        ) SELECT 1 FROM ancestors WHERE id=NEW.id) THEN
            RAISE EXCEPTION 'business account links cannot form a cycle' USING ERRCODE='23514';
        END IF;
        IF TG_OP='UPDATE' THEN
            -- Retain old exclusions before the old parent link disappears.
            FOR descendant IN WITH RECURSIVE children(id) AS (
                SELECT OLD.id UNION SELECT b.id FROM businesses b JOIN children c ON b.parent_id=c.id
            ) SELECT id FROM children LOOP
                PERFORM bizdar_inherit_account_suppression(descendant);
            END LOOP;
        END IF;
    END IF;
    IF TG_OP='UPDATE' AND (NEW.canonical_name,NEW.country,NEW.parent_id,NEW.operating_state)
        IS DISTINCT FROM (OLD.canonical_name,OLD.country,OLD.parent_id,OLD.operating_state) THEN
        NEW.identity_revision:=OLD.identity_revision+1;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER businesses_identity_guard BEFORE INSERT OR UPDATE ON businesses
    FOR EACH ROW EXECUTE FUNCTION bizdar_guard_business_identity();
CREATE FUNCTION bizdar_inherit_business_tree() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE child uuid;
BEGIN
    FOR child IN WITH RECURSIVE children(id) AS (
        SELECT NEW.id UNION SELECT b.id FROM businesses b JOIN children c ON b.parent_id=c.id
    ) SELECT id FROM children LOOP
        PERFORM bizdar_inherit_account_suppression(child);
    END LOOP;
    RETURN NEW;
END;
$$;
CREATE TRIGGER businesses_inherit_accounts AFTER INSERT OR UPDATE OF parent_id ON businesses
    FOR EACH ROW EXECUTE FUNCTION bizdar_inherit_business_tree();

CREATE TABLE suppression_commands (
    id uuid PRIMARY KEY,
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
    actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 100),
    suppression_id uuid NOT NULL REFERENCES suppressions(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER suppression_commands_immutable BEFORE UPDATE OR DELETE ON suppression_commands
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER suppression_commands_no_truncate BEFORE TRUNCATE ON suppression_commands
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE FUNCTION bizdar_suppress_command(p_command jsonb,p_actor text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE command_id uuid; suppressed uuid; prior suppression_commands;
BEGIN
    IF p_command->>'schema_version' IS DISTINCT FROM '1.0'
        OR (p_command->>'effective_at')::timestamptz>clock_timestamp()
        OR NOT isfinite((p_command->>'effective_at')::timestamptz) THEN
        RAISE EXCEPTION 'suppression cannot be delayed or use invalid time' USING ERRCODE='22023';
    END IF;
    command_id:=(p_command->>'suppression_id')::uuid;
    PERFORM pg_advisory_xact_lock(hashtextextended(command_id::text,0));
    SELECT * INTO prior FROM suppression_commands WHERE id=command_id;
    IF FOUND THEN
        IF prior.payload IS DISTINCT FROM p_command OR prior.actor IS DISTINCT FROM p_actor THEN
            RAISE EXCEPTION 'suppression command ID reused with different inputs' USING ERRCODE='BZ001';
        END IF;
        RETURN prior.suppression_id;
    END IF;
    -- Serialize account changes and propagation before looking up descendants.
    PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(current_schema()||':business-ancestry'));
    INSERT INTO suppressions(id,scope,target_key,reason,effective_at)
        VALUES(command_id,p_command->>'scope',p_command->>'target_key',p_command->>'reason',
            (p_command->>'effective_at')::timestamptz)
        ON CONFLICT(scope,target_key) DO UPDATE SET effective_at=least(suppressions.effective_at,EXCLUDED.effective_at)
        RETURNING id INTO suppressed;
    INSERT INTO suppression_commands VALUES(command_id,p_command,p_actor,suppressed,clock_timestamp());
    INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason)
        VALUES(p_actor,'suppression.applied',command_id,p_command,
            encode(sha256(convert_to(p_command::text,'UTF8')),'hex'),p_command->>'reason');
    RETURN suppressed;
END;
$$;

DO $$
DECLARE schema_name text:=current_schema(); target regprocedure; b uuid;
BEGIN
    -- Backfill legacy opt-outs into durable branch exclusions without removing history.
    FOR b IN SELECT id FROM businesses ORDER BY id LOOP PERFORM bizdar_inherit_account_suppression(b); END LOOP;
    FOR target IN SELECT p.oid::regprocedure FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname=schema_name AND p.proname IN ('bizdar_is_suppressed','bizdar_inherit_account_suppression',
        'bizdar_propagate_account_suppression','bizdar_guard_business_identity','bizdar_inherit_business_tree',
        'bizdar_suppress_command') LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,schema_name);
    END LOOP;
END;
$$;
