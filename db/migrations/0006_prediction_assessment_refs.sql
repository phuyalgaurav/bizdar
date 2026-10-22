-- Retain the exact B assessment (including raw decisions) behind every stored prediction.
CREATE TABLE prediction_assessments (
    prediction_id uuid PRIMARY KEY REFERENCES predictions(id),
    assessment_ref text NOT NULL CHECK (assessment_ref ~ '^urn:sha256:[a-f0-9]{64}$')
);
CREATE TRIGGER prediction_assessments_immutable BEFORE UPDATE OR DELETE ON prediction_assessments
    FOR EACH ROW EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
CREATE TRIGGER prediction_assessments_no_truncate BEFORE TRUNCATE ON prediction_assessments
    FOR EACH STATEMENT EXECUTE FUNCTION bizdar_reject_snapshot_mutation();
