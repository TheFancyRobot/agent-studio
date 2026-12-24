-- Optional. Apply once after 007_job_preview.sql and 008_request_retention.sql with -v runtime=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE INDEX expired_job_summaries ON studio.jobs (expires_at,id) WHERE result IS NOT NULL;

CREATE FUNCTION studio.prune_expired_summaries() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    WITH expired AS (
        SELECT j.id FROM studio.jobs j JOIN studio.retention_policy p USING (org)
        WHERE p.clear_expired_summaries AND j.result IS NOT NULL
          AND j.expires_at <= statement_timestamp()
        ORDER BY j.expires_at,j.id LIMIT 1000
        FOR UPDATE OF j SKIP LOCKED FOR SHARE OF p SKIP LOCKED
    )
    UPDATE studio.jobs j SET result=NULL FROM expired WHERE j.id=expired.id;
END;
REVOKE ALL ON FUNCTION studio.prune_expired_summaries FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.prune_expired_summaries TO :"runtime";
COMMIT;
