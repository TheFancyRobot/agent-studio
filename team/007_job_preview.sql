-- Apply once after 006_jobs.sql as schema owner with -v runtime=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

-- Browser status uses the same read boundary as recent jobs, even outside the latest 20.
CREATE FUNCTION studio.job_preview(token bytea, tenant text, proj text, env text, job uuid)
RETURNS TABLE (state text, version bigint, result bytea, spec bytea)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT s.state, s.version, s.result, j.spec
    FROM studio.job_status(token, false, tenant, proj, env, job, false) s
    JOIN studio.jobs j ON (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env);
END;
REVOKE ALL ON FUNCTION studio.job_preview FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.job_preview TO :"runtime";
COMMIT;
