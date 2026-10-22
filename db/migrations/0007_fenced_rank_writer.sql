-- All authoritative rank writes use one fenced database operation.
CREATE FUNCTION bizdar_publish_rank(
    p_job uuid, p_token uuid, p_payload text, p_fingerprint text, p_mission uuid,
    p_snapshot jsonb, p_assessments jsonb, p_captures jsonb
) RETURNS uuid LANGUAGE plpgsql AS $$
<<publication>>
DECLARE
    j jobs; run_id uuid; campaign_id uuid; mode text; cutoff timestamptz;
    previous_cutoff timestamptz; a jsonb; p jsonb; f jsonb; c jsonb;
    stored_feature feature_snapshots; stored_capture evidence_artifacts;
    stored_prediction jsonb; stored_ref text; opportunity opportunities;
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
