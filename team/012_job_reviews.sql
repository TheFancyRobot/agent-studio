-- Optional. Apply once after 010_summary_limits.sql as schema owner with -v runtime=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

ALTER TABLE studio.summary_limits ADD COLUMN reviews boolean NOT NULL DEFAULT false;
CREATE TABLE studio.job_reviews (
    job_id uuid PRIMARY KEY REFERENCES studio.jobs ON DELETE CASCADE,
    revision integer NOT NULL CHECK (revision > 0),
    reviewer uuid NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    outcome bytea NOT NULL CHECK (octet_length(outcome) BETWEEN 29 AND 512)
);
REVOKE ALL ON studio.job_reviews FROM PUBLIC;

-- A changed or cleared result cannot retain the old human decision.
CREATE FUNCTION studio.clear_job_review() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    DELETE FROM studio.job_reviews WHERE job_id = NEW.id;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION studio.clear_job_review FROM PUBLIC;
CREATE TRIGGER clear_job_review AFTER UPDATE OF result ON studio.jobs
    FOR EACH ROW WHEN (OLD.result IS DISTINCT FROM NEW.result)
    EXECUTE FUNCTION studio.clear_job_review();

CREATE FUNCTION studio.job_review(
    token bytea, tenant text, proj text, env text, job uuid, original bytea,
    previous integer, payload bytea
) RETURNS TABLE (can_review boolean, revision integer, reviewed_at timestamptz, outcome bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    actor uuid;
BEGIN
    -- Keep the reviewed summary and its policy in place through a concurrent save or cleanup.
    PERFORM 1 FROM studio.jobs j
        JOIN studio.summary_limits l USING (org,project,environment)
        JOIN studio.summary_policy p USING (org)
        WHERE (j.id,j.org,j.project,j.environment)=(job,tenant,proj,env)
          AND l.reviews AND l.days>0 AND p.days>0 AND j.state='finished'
          AND j.result=original AND j.expires_at>statement_timestamp()
        FOR SHARE OF j,l,p;
    IF NOT FOUND OR NOT studio.request_access(token,false,tenant,proj,env,'project.read',false)
      OR NOT studio.request_access(token,false,tenant,proj,env,'evidence.read',false)
    THEN RETURN; END IF;
    can_review := studio.request_access(token,false,tenant,proj,env,'evaluation.grade',false);
    IF payload IS NOT NULL THEN
        IF NOT can_review OR previous IS NULL THEN RETURN; END IF;
        SELECT a.principal INTO STRICT actor FROM studio.sessions s
            JOIN studio.passkeys k USING (credential) JOIN studio.accounts a USING (handle)
            WHERE s.digest=token AND a.org=tenant;
        IF previous=0 THEN
            INSERT INTO studio.job_reviews(job_id,revision,reviewer,outcome)
                VALUES (job,1,actor,payload) ON CONFLICT DO NOTHING;
        ELSE
            UPDATE studio.job_reviews r SET revision=r.revision+1,reviewer=actor,
                reviewed_at=statement_timestamp(),outcome=payload
                WHERE r.job_id=job AND r.revision=previous;
        END IF;
        IF NOT FOUND THEN RETURN; END IF;
    END IF;
    RETURN QUERY SELECT can_review,COALESCE(r.revision,0),r.reviewed_at,r.outcome
        FROM (VALUES (job)) j(id) LEFT JOIN studio.job_reviews r ON r.job_id=j.id;
END $$;

REVOKE ALL ON FUNCTION studio.job_review FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.job_review TO :"runtime";
COMMIT;
