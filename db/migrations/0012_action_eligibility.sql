CREATE TABLE prediction_contexts (
    prediction_id uuid PRIMARY KEY REFERENCES predictions(id),
    business_identity_revision bigint NOT NULL CHECK(business_identity_revision>0),
    official_domain text NOT NULL CHECK(length(official_domain) BETWEEN 1 AND 253),
    language text NOT NULL CHECK(length(language) BETWEEN 2 AND 20),
    identity_state text NOT NULL CHECK(identity_state='verified'),
    evidence_expires_at timestamptz NOT NULL CHECK(isfinite(evidence_expires_at))
);
CREATE TRIGGER prediction_contexts_immutable BEFORE UPDATE OR DELETE ON prediction_contexts
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER prediction_contexts_no_truncate BEFORE TRUNCATE ON prediction_contexts
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TABLE contact_routes (
    id uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses(id),
    channel text NOT NULL CHECK(channel IN ('email','phone','website_form','social','in_person')),
    target text NOT NULL CHECK(length(target) BETWEEN 1 AND 2048),
    target_hash text NOT NULL CHECK(target_hash=encode(sha256(convert_to(target,'UTF8')),'hex')),
    target_domain text,
    official_domain text NOT NULL CHECK(length(official_domain) BETWEEN 1 AND 253),
    recipient_type text NOT NULL CHECK(recipient_type IN ('corporate','sole_trader','individual','unknown')),
    language text NOT NULL CHECK(length(language) BETWEEN 2 AND 20),
    source_record_id uuid NOT NULL REFERENCES source_records(id),
    evidence_ref text NOT NULL CHECK(length(evidence_ref) BETWEEN 1 AND 4096),
    verified_at timestamptz NOT NULL CHECK(isfinite(verified_at)),
    valid_until timestamptz NOT NULL CHECK(isfinite(valid_until) AND valid_until>verified_at),
    business_identity_revision bigint NOT NULL CHECK(business_identity_revision>0),
    status text NOT NULL DEFAULT 'verified' CHECK(status IN ('verified','unresolved','disputed','deleted')),
    actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 100),
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
    UNIQUE(business_id,channel,target_hash)
);
CREATE INDEX contact_routes_business_idx ON contact_routes(business_id,channel);
CREATE INDEX contact_routes_source_idx ON contact_routes(source_record_id);
CREATE TABLE campaign_policies (
    id uuid PRIMARY KEY,
    campaign_id uuid NOT NULL REFERENCES campaigns(id),
    country text NOT NULL CHECK(country ~ '^[A-Z]{2}$'),
    sender_country text NOT NULL CHECK(sender_country ~ '^[A-Z]{2}$'),
    recipient_type text NOT NULL CHECK(recipient_type IN ('corporate','sole_trader','individual')),
    channel text NOT NULL CHECK(channel IN ('email','phone','website_form','social','in_person')),
    language text NOT NULL CHECK(length(language) BETWEEN 2 AND 20),
    basis text NOT NULL CHECK(length(basis) BETWEEN 1 AND 500),
    rule_version text NOT NULL CHECK(length(rule_version) BETWEEN 1 AND 100),
    evidence_ref text NOT NULL CHECK(length(evidence_ref) BETWEEN 1 AND 4096),
    reviewed_at timestamptz NOT NULL CHECK(isfinite(reviewed_at)),
    valid_until timestamptz NOT NULL CHECK(isfinite(valid_until) AND valid_until>reviewed_at),
    actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 100),
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object')
);
CREATE INDEX campaign_policies_campaign_idx ON campaign_policies(campaign_id);
CREATE TRIGGER campaign_policies_immutable BEFORE UPDATE OR DELETE ON campaign_policies
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER campaign_policies_no_truncate BEFORE TRUNCATE ON campaign_policies
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TABLE campaign_policy_heads (
    campaign_id uuid PRIMARY KEY REFERENCES campaigns(id),
    policy_id uuid NOT NULL REFERENCES campaign_policies(id)
);
ALTER TABLE opportunity_reviews ADD COLUMN contact_route_id uuid REFERENCES contact_routes(id);
ALTER TABLE opportunity_reviews ADD COLUMN prediction_id uuid REFERENCES predictions(id);
ALTER TABLE opportunity_reviews ADD COLUMN policy_id uuid REFERENCES campaign_policies(id);
ALTER TABLE opportunity_reviews ADD COLUMN business_identity_revision bigint;
ALTER TABLE opportunity_reviews ADD COLUMN payload jsonb;
ALTER TABLE outreach_attempts ADD COLUMN payload jsonb;
ALTER TABLE offer_versions ADD COLUMN payload jsonb;
ALTER TABLE campaigns ADD COLUMN payload jsonb;
ALTER TABLE campaigns ADD COLUMN state text NOT NULL DEFAULT 'active' CHECK(state IN ('active','paused','closed'));

CREATE FUNCTION bizdar_action_eligibility(p_business uuid,p_opportunity uuid,p_campaign uuid,
    p_route uuid,p_prediction uuid) RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE
    b businesses; o opportunities; c campaigns; route contact_routes; policy campaign_policies;
    prediction predictions; context prediction_contexts; feature feature_snapshots;
    source source_registry; reasons jsonb:='[]'; now_at timestamptz:=statement_timestamp();
BEGIN
    SELECT * INTO b FROM businesses WHERE id=p_business;
    SELECT * INTO o FROM opportunities WHERE id=p_opportunity;
    SELECT * INTO c FROM campaigns WHERE id=p_campaign;
    SELECT * INTO route FROM contact_routes WHERE id=p_route;
    SELECT * INTO prediction FROM predictions WHERE id=p_prediction;
    SELECT * INTO context FROM prediction_contexts WHERE prediction_id=p_prediction;
    SELECT * INTO feature FROM feature_snapshots WHERE feature_hash=prediction.feature_hash;
    SELECT p.* INTO policy FROM campaign_policy_heads h JOIN campaign_policies p ON p.id=h.policy_id
        WHERE h.campaign_id=p_campaign;
    SELECT s.* INTO source FROM source_records r JOIN source_releases release ON release.id=r.source_release_id
        JOIN source_registry s ON s.id=release.source_id WHERE r.id=route.source_record_id AND r.business_id=p_business;
    IF b.id IS NULL OR b.operating_state<>'active' THEN reasons:=reasons||'"business_not_active"'::jsonb; END IF;
    IF o.id IS NULL OR o.business_id IS DISTINCT FROM p_business OR o.state<>'active' THEN
        reasons:=reasons||'"opportunity_unresolved"'::jsonb; END IF;
    IF c.id IS NULL OR c.state<>'active' OR c.offer_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM offer_versions offer WHERE offer.id=c.offer_id AND offer.service=o.service
    ) THEN reasons:=reasons||'"campaign_or_offer_unavailable"'::jsonb; END IF;
    IF route.id IS NULL OR route.business_id IS DISTINCT FROM p_business OR route.status<>'verified'
        OR route.business_identity_revision IS DISTINCT FROM b.identity_revision
        OR route.verified_at>now_at OR route.valid_until<=now_at OR route.channel IS DISTINCT FROM c.channel THEN
        reasons:=reasons||'"contact_unresolved_stale_or_incompatible"'::jsonb; END IF;
    IF source.id IS NULL OR source.policy_status<>'allowed'
        OR (source.policy_valid_until IS NOT NULL AND source.policy_valid_until<=now_at) THEN
        reasons:=reasons||'"source_not_currently_admitted"'::jsonb; END IF;
    IF policy.id IS NULL OR policy.country IS DISTINCT FROM b.country
        OR policy.recipient_type IS DISTINCT FROM route.recipient_type
        OR policy.channel IS DISTINCT FROM route.channel OR policy.language IS DISTINCT FROM route.language
        OR policy.reviewed_at>now_at OR policy.valid_until<=now_at THEN
        reasons:=reasons||'"policy_unknown_expired_or_incompatible"'::jsonb; END IF;
    IF prediction.id IS NULL OR prediction.business_id IS DISTINCT FROM p_business
        OR prediction.opportunity_id IS DISTINCT FROM p_opportunity OR prediction.severity IS NULL
        OR context.prediction_id IS NULL OR context.business_identity_revision IS DISTINCT FROM b.identity_revision
        OR context.official_domain IS DISTINCT FROM route.official_domain
        OR context.language IS DISTINCT FROM route.language OR context.evidence_expires_at<=now_at
        OR feature.cutoff_at>now_at
        OR feature.cutoff_at<now_at-interval '30 days'
        OR EXISTS(SELECT 1 FROM prediction_assessments a JOIN feature_snapshots f ON f.feature_hash=prediction.feature_hash
            WHERE a.prediction_id=p_prediction AND f.cutoff_at IS NULL) THEN
        reasons:=reasons||'"prediction_identity_language_or_evidence_unresolved"'::jsonb; END IF;
    IF bizdar_is_suppressed(p_business,p_campaign,route.official_domain,route.target_hash)
        OR bizdar_is_suppressed(p_business,p_campaign,route.target_domain,route.target_hash) THEN
        reasons:=reasons||'"suppressed"'::jsonb; END IF;
    RETURN jsonb_build_object('eligible',jsonb_array_length(reasons)=0,'reasons',reasons,
        'policy_id',policy.id,'identity_revision',b.identity_revision,'route_id',route.id,
        'prediction_id',prediction.id,'evaluated_at',now_at);
END;
$$;

CREATE OR REPLACE FUNCTION bizdar_publish_rank(
    p_job uuid, p_token uuid, p_payload text, p_fingerprint text, p_mission uuid,
    p_snapshot jsonb, p_assessments jsonb, p_captures jsonb
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER AS $$
<<publication>>
DECLARE
    j jobs; run_id uuid; campaign_id uuid; mode text; cutoff timestamptz;
    previous_cutoff timestamptz; a jsonb; p jsonb; f jsonb; c jsonb;
    stored_feature feature_snapshots; stored_capture evidence_artifacts;
    stored_prediction jsonb; stored_context prediction_contexts; business businesses; stored_ref text; opportunity opportunities;
BEGIN
    SELECT * INTO j FROM jobs WHERE id = p_job FOR UPDATE;
    IF NOT FOUND OR j.status <> 'running' OR j.lease_token IS DISTINCT FROM p_token
        OR j.lease_until <= clock_timestamp() THEN
        RAISE EXCEPTION 'job lease is no longer current' USING ERRCODE = 'BZ002';
    END IF;
    IF j.job_type <> 'rank_refresh' OR j.entity_id IS NOT NULL
        OR j.payload_ref IS DISTINCT FROM p_payload
        OR j.input_fingerprint IS DISTINCT FROM p_fingerprint
        OR j.mission_id IS DISTINCT FROM p_mission THEN
        RAISE EXCEPTION 'claimed publication inputs differ' USING ERRCODE = 'BZ001';
    END IF;
    IF jsonb_typeof(p_snapshot) IS DISTINCT FROM 'object'
        OR jsonb_typeof(p_assessments) IS DISTINCT FROM 'array'
        OR jsonb_typeof(p_captures) IS DISTINCT FROM 'array'
        OR jsonb_array_length(p_assessments) > 10000 THEN
        RAISE EXCEPTION 'invalid publication input' USING ERRCODE = '22023';
    END IF;
    run_id := (p_snapshot->>'run_id')::uuid;
    campaign_id := (p_snapshot->>'campaign_id')::uuid;
    mode := p_snapshot->>'mode';
    cutoff := (p_snapshot->>'cutoff_at')::timestamptz;
    IF p_snapshot->>'maturity' IS DISTINCT FROM 'provisional'
        OR jsonb_typeof(p_snapshot->'entries') IS DISTINCT FROM 'array'
        OR jsonb_array_length(p_snapshot->'entries') <> jsonb_array_length(p_assessments)
        OR (SELECT count(DISTINCT x->'prediction'->>'prediction_id')
            FROM jsonb_array_elements(p_assessments) x) <> jsonb_array_length(p_assessments)
        OR EXISTS (SELECT 1 FROM jsonb_array_elements(p_snapshot->'entries') e WHERE NOT EXISTS (
            SELECT 1 FROM jsonb_array_elements(p_assessments) x
            WHERE x->'prediction'->>'prediction_id' = e->>'prediction_id')) THEN
        RAISE EXCEPTION 'selected assessments do not match provisional snapshot'
            USING ERRCODE = '23514';
    END IF;
    PERFORM 1 FROM campaigns WHERE id = publication.campaign_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'campaign not registered' USING ERRCODE = '23503'; END IF;
    SELECT r.cutoff_at INTO previous_cutoff FROM campaign_rank_heads h
        JOIN ranking_runs r ON r.id = h.run_id
        WHERE h.campaign_id = publication.campaign_id AND h.mode = publication.mode;
    IF previous_cutoff > cutoff THEN
        RAISE EXCEPTION 'an older cutoff cannot replace the current campaign run'
            USING ERRCODE = '22023';
    END IF;
    FOR c IN SELECT value FROM jsonb_array_elements(p_captures)
        ORDER BY value->>'artifact_id' LOOP
        SELECT * INTO stored_capture FROM evidence_artifacts
            WHERE id = (c->>'artifact_id')::uuid FOR SHARE;
        IF NOT FOUND OR stored_capture.sha256 IS DISTINCT FROM c->>'sha256'
            OR stored_capture.path IS DISTINCT FROM c->>'path'
            OR stored_capture.source_url IS DISTINCT FROM c->>'source_url'
            OR stored_capture.mime_type IS DISTINCT FROM c->>'mime_type'
            OR stored_capture.byte_count IS DISTINCT FROM (c->>'byte_count')::bigint
            OR stored_capture.captured_at IS DISTINCT FROM (c->>'captured_at')::timestamptz THEN
            RAISE EXCEPTION 'capture provenance is not registered or differs'
                USING ERRCODE = '23514';
        END IF;
    END LOOP;
    FOR a IN SELECT value FROM jsonb_array_elements(p_assessments)
        ORDER BY value->'prediction'->>'prediction_id' LOOP
        p := a->'prediction'; f := a->'feature';
        SELECT * INTO opportunity FROM opportunities WHERE id = (p->>'opportunity_id')::uuid
            AND business_id = (p->>'business_id')::uuid AND service = p->>'service'
            AND state = 'active' FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'active opportunity ownership mismatch' USING ERRCODE = '23503';
        END IF;
        INSERT INTO feature_snapshots(feature_hash,business_id,service,cutoff_at,payload_ref)
            VALUES (p->>'feature_hash', (p->>'business_id')::uuid, p->>'service',
                (f->>'cutoff_at')::timestamptz, f->>'payload_ref') ON CONFLICT DO NOTHING;
        SELECT * INTO stored_feature FROM feature_snapshots WHERE feature_hash = p->>'feature_hash';
        IF stored_feature.business_id IS DISTINCT FROM (p->>'business_id')::uuid
            OR stored_feature.service IS DISTINCT FROM p->>'service'
            OR stored_feature.cutoff_at IS DISTINCT FROM (f->>'cutoff_at')::timestamptz
            OR stored_feature.payload_ref IS DISTINCT FROM f->>'payload_ref' THEN
            RAISE EXCEPTION 'feature hash reused with different metadata' USING ERRCODE = 'BZ001';
        END IF;
        INSERT INTO predictions(payload) VALUES (p) ON CONFLICT DO NOTHING;
        SELECT payload INTO stored_prediction FROM predictions WHERE id = (p->>'prediction_id')::uuid;
        IF stored_prediction IS DISTINCT FROM p THEN
            RAISE EXCEPTION 'prediction ID reused with different payload' USING ERRCODE = 'BZ001';
        END IF;
        INSERT INTO prediction_assessments VALUES ((p->>'prediction_id')::uuid,a->>'assessment_ref')
            ON CONFLICT DO NOTHING;
        SELECT assessment_ref INTO stored_ref FROM prediction_assessments
            WHERE prediction_id = (p->>'prediction_id')::uuid;
        IF stored_ref IS DISTINCT FROM a->>'assessment_ref' THEN
            RAISE EXCEPTION 'prediction ID reused with a different assessment' USING ERRCODE = 'BZ001';
        END IF;
        SELECT * INTO business FROM businesses WHERE id=(p->>'business_id')::uuid FOR SHARE;
        IF business.canonical_name IS DISTINCT FROM a->'context'->>'canonical_name'
            OR a->'context'->>'identity_state' IS DISTINCT FROM 'verified' THEN
            RAISE EXCEPTION 'prediction identity context differs' USING ERRCODE='23514';
        END IF;
        INSERT INTO prediction_contexts VALUES ((p->>'prediction_id')::uuid,business.identity_revision,
            a->'context'->>'official_domain',a->'context'->>'language','verified',
            (a->'context'->>'evidence_expires_at')::timestamptz) ON CONFLICT DO NOTHING;
        SELECT * INTO stored_context FROM prediction_contexts WHERE prediction_id=(p->>'prediction_id')::uuid;
        IF stored_context.business_identity_revision IS DISTINCT FROM business.identity_revision
            OR stored_context.official_domain IS DISTINCT FROM a->'context'->>'official_domain'
            OR stored_context.language IS DISTINCT FROM a->'context'->>'language'
            OR stored_context.evidence_expires_at IS DISTINCT FROM (a->'context'->>'evidence_expires_at')::timestamptz THEN
            RAISE EXCEPTION 'prediction context changed' USING ERRCODE='BZ001';
        END IF;
    END LOOP;
    INSERT INTO ranking_runs(id,campaign_id,mode,maturity,cutoff_at,input_hash,
        model_revision,snapshot,job_id)
        VALUES (run_id,campaign_id,mode,p_snapshot->>'maturity',cutoff,
            p_snapshot->>'input_hash',p_snapshot->>'model_revision',p_snapshot,p_job);
    INSERT INTO ranking_entries(run_id,rank_position,business_id,opportunity_id,prediction_id,sort_reasons)
        SELECT run_id,(e->>'rank_position')::integer,(e->>'business_id')::uuid,
            (e->>'opportunity_id')::uuid,(e->>'prediction_id')::uuid,e->'sort_reasons'
        FROM jsonb_array_elements(p_snapshot->'entries') e ORDER BY (e->>'rank_position')::integer;
    UPDATE ranking_runs SET status='published',published_at=clock_timestamp() WHERE id=publication.run_id;
    INSERT INTO campaign_rank_heads VALUES (campaign_id,mode,run_id)
        ON CONFLICT ON CONSTRAINT campaign_rank_heads_pkey DO UPDATE SET run_id=EXCLUDED.run_id;
    PERFORM bizdar_finish_job(p_job,p_token,'record:' || run_id::text);
    RETURN run_id;
END;
$$;

DO $$
DECLARE target regprocedure;
BEGIN
    FOREACH target IN ARRAY ARRAY['bizdar_publish_rank(uuid,uuid,text,text,uuid,jsonb,jsonb,jsonb)'::regprocedure,
        'bizdar_action_eligibility(uuid,uuid,uuid,uuid,uuid)'::regprocedure] LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC',target);
        EXECUTE format('ALTER FUNCTION %s SET search_path TO pg_catalog,%I,pg_temp',target,current_schema());
    END LOOP;
END;
$$;

CREATE TABLE workflow_commands (
    id uuid PRIMARY KEY,
    kind text NOT NULL,
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
    actor text NOT NULL CHECK(length(actor) BETWEEN 1 AND 100),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER workflow_commands_immutable BEFORE UPDATE OR DELETE ON workflow_commands
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER workflow_commands_no_truncate BEFORE TRUNCATE ON workflow_commands
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE FUNCTION bizdar_workflow_record(p_kind text,p_body jsonb,p_actor text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE
    identifier uuid; prior workflow_commands; b businesses; c campaigns; review opportunity_reviews;
    route contact_routes; eligibility jsonb; saved_policy uuid;
BEGIN
    IF p_body->>'schema_version' IS DISTINCT FROM '1.0' OR jsonb_typeof(p_body) IS DISTINCT FROM 'object'
        OR p_actor IS NULL OR length(btrim(p_actor)) NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'invalid workflow command' USING ERRCODE='22023';
    END IF;
    identifier:=(p_body->>'id')::uuid;
    PERFORM pg_advisory_xact_lock(hashtextextended(identifier::text,1));
    SELECT * INTO prior FROM workflow_commands WHERE id=identifier;
    IF FOUND THEN
        IF (prior.kind,prior.payload,prior.actor) IS DISTINCT FROM (p_kind,p_body,p_actor) THEN
            RAISE EXCEPTION 'workflow ID reused with different inputs' USING ERRCODE='BZ001';
        END IF;
        RETURN identifier;
    END IF;
    -- Operator gate mutations and action recording share a short serialization boundary.
    PERFORM pg_advisory_xact_lock(hashtext(current_database()),hashtext(current_schema()||':business-ancestry'));
    IF p_kind='offer' THEN
        INSERT INTO offer_versions(id,service,label,currency,quoted_amount,delivery_commitment,payload)
            VALUES(identifier,p_body->>'service',p_body->>'label',p_body->>'currency',
                (p_body->>'quoted_amount')::numeric,p_body->>'delivery_commitment',p_body);
    ELSIF p_kind='campaign' THEN
        INSERT INTO campaigns(id,name,offer_id,channel,payload)
            VALUES(identifier,p_body->>'name',(p_body->>'offer_id')::uuid,p_body->>'channel',p_body);
    ELSIF p_kind='route' THEN
        SELECT * INTO b FROM businesses WHERE id=(p_body->>'business_id')::uuid FOR SHARE;
        IF NOT FOUND OR (p_body->>'verified_at')::timestamptz>clock_timestamp() THEN
            RAISE EXCEPTION 'route must have observed identity/source evidence' USING ERRCODE='23514';
        END IF;
        IF NOT EXISTS(SELECT 1 FROM source_records WHERE id=(p_body->>'source_record_id')::uuid AND business_id=b.id) THEN
            RAISE EXCEPTION 'route source record belongs to another business' USING ERRCODE='23514';
        END IF;
        IF p_body->>'channel'='email' AND (p_body->>'target' !~ '^[^[:space:]@]+@[^[:space:]@]+$'
            OR split_part(p_body->>'target','@',2) IS DISTINCT FROM p_body->>'target_domain') THEN
            RAISE EXCEPTION 'email route domain does not match its target' USING ERRCODE='23514';
        END IF;
        INSERT INTO contact_routes(id,business_id,channel,target,target_hash,target_domain,official_domain,
            recipient_type,language,source_record_id,evidence_ref,verified_at,valid_until,business_identity_revision,actor,payload)
            VALUES(identifier,b.id,p_body->>'channel',p_body->>'target',
                encode(sha256(convert_to(p_body->>'target','UTF8')),'hex'),p_body->>'target_domain',
                p_body->>'official_domain',p_body->>'recipient_type',p_body->>'language',
                (p_body->>'source_record_id')::uuid,p_body->>'evidence_ref',
                (p_body->>'verified_at')::timestamptz,(p_body->>'valid_until')::timestamptz,b.identity_revision,p_actor,p_body);
    ELSIF p_kind='policy' THEN
        IF (p_body->>'reviewed_at')::timestamptz>clock_timestamp() THEN
            RAISE EXCEPTION 'policy must be reviewed before activation' USING ERRCODE='23514';
        END IF;
        INSERT INTO campaign_policies(id,campaign_id,country,sender_country,recipient_type,channel,language,
            basis,rule_version,evidence_ref,reviewed_at,valid_until,actor,payload)
            VALUES(identifier,(p_body->>'campaign_id')::uuid,p_body->>'country',p_body->>'sender_country',
                p_body->>'recipient_type',p_body->>'channel',p_body->>'language',p_body->>'basis',
                p_body->>'rule_version',p_body->>'evidence_ref',(p_body->>'reviewed_at')::timestamptz,
                (p_body->>'valid_until')::timestamptz,p_actor,p_body);
        INSERT INTO campaign_policy_heads VALUES((p_body->>'campaign_id')::uuid,identifier)
            ON CONFLICT(campaign_id) DO UPDATE SET policy_id=EXCLUDED.policy_id;
    ELSIF p_kind='review' THEN
        eligibility:=bizdar_action_eligibility((p_body->>'business_id')::uuid,(p_body->>'opportunity_id')::uuid,
            (p_body->>'campaign_id')::uuid,(p_body->>'route_id')::uuid,(p_body->>'prediction_id')::uuid);
        IF NOT (eligibility->>'eligible')::boolean THEN
            RAISE EXCEPTION 'review is blocked by current eligibility' USING ERRCODE='BZ003';
        END IF;
        SELECT * INTO c FROM campaigns WHERE id=(p_body->>'campaign_id')::uuid;
        INSERT INTO opportunity_reviews(id,business_id,opportunity_id,campaign_id,offer_id,service,
            actor,evidence_ref,contact_route_id,prediction_id,policy_id,business_identity_revision,payload)
            SELECT identifier,(p_body->>'business_id')::uuid,o.id,c.id,c.offer_id,o.service,p_actor,
                p_body->>'evidence_ref',(p_body->>'route_id')::uuid,(p_body->>'prediction_id')::uuid,
                (eligibility->>'policy_id')::uuid,(eligibility->>'identity_revision')::bigint,p_body
            FROM opportunities o WHERE o.id=(p_body->>'opportunity_id')::uuid;
    ELSIF p_kind='attempt' THEN
        SELECT * INTO review FROM opportunity_reviews WHERE id=(p_body->>'review_id')::uuid;
        IF NOT FOUND OR review.contact_route_id IS NULL OR review.prediction_id IS NULL
            OR (p_body->>'attempted_at')::timestamptz>clock_timestamp() THEN
            RAISE EXCEPTION 'manual attempt requires an observed reviewed record' USING ERRCODE='23514';
        END IF;
        eligibility:=bizdar_action_eligibility(review.business_id,review.opportunity_id,review.campaign_id,
            review.contact_route_id,review.prediction_id);
        SELECT policy_id INTO saved_policy FROM campaign_policy_heads WHERE campaign_id=review.campaign_id;
        SELECT * INTO c FROM campaigns WHERE id=review.campaign_id;
        IF NOT (eligibility->>'eligible')::boolean OR saved_policy IS DISTINCT FROM review.policy_id
            OR c.offer_id IS DISTINCT FROM review.offer_id
            OR (eligibility->>'identity_revision')::bigint IS DISTINCT FROM review.business_identity_revision THEN
            RAISE EXCEPTION 'attempt is blocked or review is no longer current' USING ERRCODE='BZ003';
        END IF;
        SELECT * INTO route FROM contact_routes WHERE id=review.contact_route_id;
        INSERT INTO outreach_attempts(id,review_id,business_id,opportunity_id,campaign_id,offer_id,channel,
            attempted_at,actor,domain,contact_hash,eligibility_snapshot,evidence_ref,payload)
            VALUES(identifier,review.id,review.business_id,review.opportunity_id,review.campaign_id,review.offer_id,
                route.channel,(p_body->>'attempted_at')::timestamptz,p_actor,route.official_domain,
                route.target_hash,eligibility,p_body->>'evidence_ref',p_body);
    ELSE RAISE EXCEPTION 'unknown workflow command kind' USING ERRCODE='22023';
    END IF;
    INSERT INTO workflow_commands(id,kind,payload,actor) VALUES(identifier,p_kind,p_body,p_actor);
    INSERT INTO audit_events(actor,action,entity_id,payload,payload_sha256,reason)
        VALUES(p_actor,'workflow.'||p_kind,identifier,p_body,
            encode(sha256(convert_to(p_body::text,'UTF8')),'hex'),'operator workflow command');
    RETURN identifier;
END;
$$;
DO $$
BEGIN
    REVOKE ALL ON FUNCTION bizdar_workflow_record(text,jsonb,text) FROM PUBLIC;
    EXECUTE format('ALTER FUNCTION bizdar_workflow_record(text,jsonb,text) SET search_path TO pg_catalog,%I,pg_temp',current_schema());
END;
$$;
