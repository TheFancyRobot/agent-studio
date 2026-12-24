-- Optional. Apply once after 007_job_preview.sql and 008_request_retention.sql with -v runtime=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE INDEX expired_job_summaries ON studio.jobs (org,expires_at,id) WHERE result IS NOT NULL;

CREATE FUNCTION studio.prune_expired_summaries() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    WITH policies AS (
        SELECT org FROM studio.retention_policy
        WHERE clear_expired_summaries FOR SHARE SKIP LOCKED
    ), expired AS (
        SELECT batch.id FROM policies p CROSS JOIN LATERAL (
            SELECT j.id,j.expires_at FROM studio.jobs j
            WHERE j.org=p.org AND j.result IS NOT NULL
              AND j.expires_at <= statement_timestamp()
            ORDER BY j.expires_at,j.id LIMIT 1000 FOR UPDATE SKIP LOCKED
        ) batch ORDER BY batch.expires_at,batch.id LIMIT 1000
    )
    UPDATE studio.jobs j SET result=NULL FROM expired WHERE j.id=expired.id;
END;
REVOKE ALL ON FUNCTION studio.prune_expired_summaries FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.prune_expired_summaries TO :"runtime";
COMMIT;
