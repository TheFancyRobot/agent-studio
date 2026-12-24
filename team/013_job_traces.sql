-- Optional. Run once after 010_summary_limits.sql with -v runtime=... -v worker=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

ALTER TABLE studio.summary_limits ADD COLUMN traces boolean NOT NULL DEFAULT false;
CREATE TABLE studio.job_traces (
    job_id uuid PRIMARY KEY REFERENCES studio.jobs ON DELETE CASCADE,
    payload bytea NOT NULL CHECK (octet_length(payload) BETWEEN 29 AND 65536)
);
REVOKE ALL ON studio.job_traces FROM PUBLIC;

CREATE FUNCTION studio.clear_job_trace() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    DELETE FROM studio.job_traces WHERE job_id = NEW.id;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION studio.clear_job_trace FROM PUBLIC;
CREATE TRIGGER clear_job_trace AFTER UPDATE OF result ON studio.jobs
    FOR EACH ROW WHEN (OLD.result IS DISTINCT FROM NEW.result)
    EXECUTE FUNCTION studio.clear_job_trace();

-- Only the original, still mapped worker may attach one trace to the published result.
CREATE FUNCTION studio.share_trace(tenant text, proj text, env text, job uuid, original bytea, data bytea)
RETURNS TABLE (version bigint, result bytea, trace bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    SELECT j.version,j.result INTO version,result FROM studio.jobs j
        JOIN studio.workers w USING (org,project,environment)
        JOIN studio.summary_limits l USING (org,project,environment)
        JOIN studio.summary_policy p USING (org)
        WHERE (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env)
          AND j.worker=session_user AND w.login=session_user
          AND l.traces AND l.days>0 AND p.days>0 AND j.state='finished'
          AND j.result IS NOT NULL AND j.expires_at>statement_timestamp()
          AND (data IS NULL OR j.result=original)
        FOR SHARE OF j,w,l,p;
    IF NOT FOUND THEN RETURN; END IF;
    IF data IS NOT NULL THEN
        INSERT INTO studio.job_traces VALUES (job,data) ON CONFLICT DO NOTHING;
    END IF;
    SELECT t.payload INTO trace FROM studio.job_traces t WHERE t.job_id=job;
    RETURN NEXT;
END $$;

-- Use the same grants and expiry as status, including on every download.
CREATE FUNCTION studio.job_trace(token bytea, service boolean, tenant text, proj text, env text, job uuid)
RETURNS TABLE (state text, version bigint, result bytea, spec bytea, trace bytea)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT s.state,s.version,s.result,CASE WHEN NOT service THEN j.spec END,t.payload
    FROM studio.job_status(token,service,tenant,proj,env,job,false) s
    JOIN studio.jobs j ON (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env)
    LEFT JOIN studio.summary_limits l USING (org,project,environment)
    LEFT JOIN studio.job_traces t ON t.job_id=j.id AND l.traces AND s.result IS NOT NULL;
END;
REVOKE ALL ON FUNCTION studio.share_trace,studio.job_trace FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.share_trace TO :"worker";
GRANT EXECUTE ON FUNCTION studio.job_trace TO :"runtime";
COMMIT;
