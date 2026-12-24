-- Optional. Apply once after 007_job_preview.sql as schema owner.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE TABLE studio.summary_limits (
    org studio.slug,
    project studio.slug,
    environment studio.slug,
    days integer NOT NULL CHECK (days BETWEEN 0 AND 3650),
    PRIMARY KEY (org,project,environment),
    FOREIGN KEY (org,project,environment) REFERENCES studio.environments
);

-- A limit cannot grant sharing. No organization policy means no window.
CREATE VIEW studio.summary_windows AS
    SELECT e.org,e.project,e.environment,LEAST(p.days,COALESCE(l.days,p.days)) AS days
    FROM studio.environments e JOIN studio.summary_policy p USING (org)
    LEFT JOIN studio.summary_limits l USING (org,project,environment);
REVOKE ALL ON studio.summary_limits,studio.summary_windows FROM PUBLIC;

-- Replace in place to preserve existing login grants and the job_preview dependency.
CREATE OR REPLACE FUNCTION studio.job_status(
    token bytea, service boolean, tenant text, proj text, env text, job uuid, cancel boolean
) RETURNS TABLE (state text, version bigint, result bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF cancel THEN
        IF studio.request_access(token,service,tenant,proj,env,'run.cancel',false) THEN
            RETURN QUERY UPDATE studio.jobs j SET state='cancelled'
                WHERE (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env)
                AND j.state IN ('queued','cancelled')
                RETURNING j.state,j.version,NULL::bytea;
        END IF;
    ELSIF studio.request_access(token,service,tenant,proj,env,'evidence.read',false)
      AND studio.request_access(token,service,tenant,proj,env,'project.read',false) THEN
        RETURN QUERY SELECT j.state,j.version,
            CASE WHEN j.expires_at > statement_timestamp() AND p.days > 0 THEN j.result END
            FROM studio.jobs j LEFT JOIN studio.summary_windows p USING (org,project,environment)
            WHERE (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env);
    END IF;
END $$;

-- A committed claim is never returned to the queue, even if a worker disappears.
CREATE OR REPLACE FUNCTION studio.claim_job(job uuid, recover boolean)
RETURNS TABLE (org text,project text,environment text,version bigint,spec bytea,share boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    task studio.jobs;
BEGIN
    SELECT j.* INTO task FROM studio.jobs j JOIN studio.workers w USING (org,project,environment)
        WHERE j.id=job AND w.login=session_user FOR UPDATE OF j;
    IF NOT FOUND THEN RETURN; END IF;
    IF recover THEN
        IF task.state <> 'running' OR task.worker <> session_user THEN RETURN; END IF;
    ELSE
        IF task.state <> 'queued' THEN RETURN; END IF;
        IF NOT studio.allowed(task.principal,task.org,task.project,task.environment,'run.start')
          OR NOT studio.allowed(task.principal,task.org,task.project,task.environment,'project.read')
          OR (task.service_key IS NOT NULL AND NOT EXISTS (
              SELECT FROM studio.service_keys k WHERE k.id=task.service_key AND k.org=task.org
              AND k.principal=task.principal AND k.revoked_at IS NULL AND k.expires_at>statement_timestamp()
          )) THEN
            UPDATE studio.jobs SET state='cancelled' WHERE id=job;
            RETURN;
        END IF;
        -- Recovery cannot authorize broader sharing than the original pickup.
        task.share_days := COALESCE((SELECT p.days FROM studio.summary_windows p
            WHERE (p.org,p.project,p.environment)=(task.org,task.project,task.environment)),0);
        UPDATE studio.jobs SET state='running', worker=session_user, share_days=task.share_days WHERE id=job;
    END IF;
    RETURN QUERY SELECT task.org::text,task.project::text,task.environment::text,task.version,task.spec,
        task.share_days>0 AND EXISTS (SELECT FROM studio.summary_windows p
            WHERE (p.org,p.project,p.environment)=(task.org,task.project,task.environment) AND p.days>0);
END $$;

CREATE OR REPLACE FUNCTION studio.finish_job(job uuid, summary bytea)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    WITH saved AS (
        UPDATE studio.jobs j SET state='finished', result=summary,
            expires_at=CASE WHEN summary IS NOT NULL
                THEN statement_timestamp()+LEAST(j.share_days,p.days)*interval '24 hours' END
        FROM studio.workers w LEFT JOIN studio.summary_windows p USING (org,project,environment)
        WHERE j.id=job AND j.worker=session_user AND w.login=session_user
          AND (j.org,j.project,j.environment)=(w.org,w.project,w.environment)
          AND j.state='running' AND (summary IS NULL OR (p.days>0 AND j.share_days>0)) RETURNING j.id
    )
    SELECT EXISTS (SELECT FROM saved);
END;
COMMIT;
