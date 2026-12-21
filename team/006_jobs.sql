-- Optional. Run once as schema owner after the catalog with -v runtime=... -v worker=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

-- No policy row means status only. The operator opts in per organization.
CREATE TABLE studio.summary_policy (
    org studio.slug PRIMARY KEY REFERENCES studio.organizations,
    days integer NOT NULL CHECK (days BETWEEN 0 AND 3650)
);
CREATE TABLE studio.workers (
    login name PRIMARY KEY,
    org studio.slug NOT NULL,
    project studio.slug NOT NULL,
    environment studio.slug NOT NULL,
    FOREIGN KEY (org,project,environment) REFERENCES studio.environments
);
CREATE TABLE studio.jobs (
    id uuid PRIMARY KEY,
    org studio.slug NOT NULL,
    project studio.slug NOT NULL,
    environment studio.slug NOT NULL,
    version bigint NOT NULL,
    principal uuid NOT NULL,
    service_key uuid,
    submitted timestamptz NOT NULL DEFAULT statement_timestamp(),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','running','finished','cancelled')),
    spec bytea NOT NULL CHECK (octet_length(spec) BETWEEN 29 AND 2048),
    worker name,
    share_days integer NOT NULL DEFAULT 0 CHECK (share_days BETWEEN 0 AND 3650),
    expires_at timestamptz,
    result bytea CHECK (octet_length(result) BETWEEN 29 AND 65536),
    FOREIGN KEY (org,project,environment,version) REFERENCES studio.project_versions,
    FOREIGN KEY (org,principal) REFERENCES studio.principals
);
REVOKE ALL ON studio.workers,studio.jobs,studio.summary_policy FROM PUBLIC;

CREATE FUNCTION studio.submit_job(
    token bytea, service boolean, tenant text, proj text, env text,
    job uuid, published bigint, payload bytea
) RETURNS bytea LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    actor uuid;
    key_id uuid;
    saved bytea;
BEGIN
    IF NOT studio.request_access(token,service,tenant,proj,env,'run.start',false)
       OR NOT studio.request_access(token,service,tenant,proj,env,'project.read',false) THEN
        RETURN NULL;
    END IF;
    IF service THEN
        SELECT principal,id INTO STRICT actor,key_id FROM studio.service_keys WHERE digest=token;
    ELSE
        SELECT a.principal INTO STRICT actor FROM studio.sessions s JOIN studio.passkeys k USING (credential)
            JOIN studio.accounts a USING (handle) WHERE s.digest=token;
    END IF;
    INSERT INTO studio.jobs (id,org,project,environment,version,principal,service_key,spec)
        SELECT job,tenant,proj,env,published,actor,key_id,payload
        WHERE published = (SELECT max(version) FROM studio.project_versions
            WHERE (org,project,environment)=(tenant,proj,env))
        ON CONFLICT DO NOTHING;
    SELECT spec INTO saved FROM studio.jobs
        WHERE (id,org,project,environment,principal,version)=(job,tenant,proj,env,actor,published);
    RETURN saved;
END $$;

CREATE FUNCTION studio.job_status(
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
            FROM studio.jobs j LEFT JOIN studio.summary_policy p ON p.org=j.org
            WHERE (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env);
    END IF;
END $$;

CREATE INDEX recent_jobs ON studio.jobs (org,project,environment,submitted DESC,id);

CREATE FUNCTION studio.recent_jobs(
    token bytea, service boolean, tenant text, proj text, env text
) RETURNS TABLE (id uuid,state text,version bigint,spec bytea,submitted timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF studio.request_access(token,service,tenant,proj,env,'evidence.read',false)
      AND studio.request_access(token,service,tenant,proj,env,'project.read',false) THEN
        RETURN QUERY SELECT j.id,j.state,j.version,j.spec,j.submitted FROM studio.jobs j
            WHERE (j.org,j.project,j.environment)=(tenant,proj,env)
            ORDER BY j.submitted DESC,j.id LIMIT 20;
    END IF;
END $$;

CREATE FUNCTION studio.job_permissions(
    token bytea, service boolean, tenant text, proj text, env text
) RETURNS TABLE (can_start boolean,can_cancel boolean,can_read boolean)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT studio.request_access(token,service,tenant,proj,env,'run.start',false),
        studio.request_access(token,service,tenant,proj,env,'run.cancel',false),
        studio.request_access(token,service,tenant,proj,env,'evidence.read',false)
    WHERE studio.request_access(token,service,tenant,proj,env,'project.read',false);
END;

-- A committed claim is never returned to the queue, even if a worker disappears.
CREATE FUNCTION studio.claim_job(job uuid, recover boolean)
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
        task.share_days := COALESCE((SELECT p.days FROM studio.summary_policy p WHERE p.org=task.org),0);
        UPDATE studio.jobs SET state='running', worker=session_user, share_days=task.share_days WHERE id=job;
    END IF;
    RETURN QUERY SELECT task.org::text,task.project::text,task.environment::text,task.version,task.spec,
        task.share_days>0 AND EXISTS (SELECT FROM studio.summary_policy p WHERE p.org=task.org AND p.days>0);
END $$;

CREATE FUNCTION studio.finish_job(job uuid, summary bytea)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    WITH saved AS (
        UPDATE studio.jobs j SET state='finished', result=summary,
            expires_at=CASE WHEN summary IS NOT NULL
                THEN statement_timestamp()+LEAST(j.share_days,p.days)*interval '24 hours' END
        FROM studio.workers w LEFT JOIN studio.summary_policy p ON p.org=w.org
        WHERE j.id=job AND j.worker=session_user AND w.login=session_user
          AND (j.org,j.project,j.environment)=(w.org,w.project,w.environment)
          AND j.state='running' AND (summary IS NULL OR (p.days>0 AND j.share_days>0)) RETURNING j.id
    )
    SELECT EXISTS (SELECT FROM saved);
END;
REVOKE ALL ON FUNCTION studio.submit_job,studio.job_status,studio.recent_jobs,studio.job_permissions,studio.claim_job,studio.finish_job FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.submit_job,studio.job_status,studio.recent_jobs,studio.job_permissions TO :"runtime";
GRANT USAGE ON SCHEMA studio TO :"worker";
GRANT EXECUTE ON FUNCTION studio.claim_job,studio.finish_job TO :"worker";
COMMIT;
