-- Optional. Apply once after 012_job_reviews.sql as schema owner with -v runtime=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

ALTER TABLE studio.summary_limits ADD COLUMN assignments boolean NOT NULL DEFAULT false;
CREATE TABLE studio.job_assignments (
    job_id uuid PRIMARY KEY REFERENCES studio.jobs ON DELETE CASCADE,
    revision bigint NOT NULL CHECK (revision > 0),
    reviewer uuid REFERENCES studio.accounts(handle) ON DELETE SET NULL
);
CREATE INDEX ON studio.job_assignments (reviewer);
REVOKE ALL ON studio.job_assignments FROM PUBLIC;

-- Account reset clears the foreign key. Reject edits opened before that change too.
CREATE FUNCTION studio.advance_assignment() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    NEW.revision := OLD.revision+1;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION studio.advance_assignment FROM PUBLIC;
CREATE TRIGGER advance_assignment BEFORE UPDATE OF reviewer ON studio.job_assignments
    FOR EACH ROW EXECUTE FUNCTION studio.advance_assignment();

CREATE OR REPLACE FUNCTION studio.clear_job_review() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    DELETE FROM studio.job_reviews WHERE job_id = NEW.id;
    DELETE FROM studio.job_assignments WHERE job_id = NEW.id;
    RETURN NEW;
END $$;

CREATE FUNCTION studio.review_assignment(
    token bytea, tenant text, proj text, env text, job uuid, original bytea,
    previous integer, target text
) RETURNS TABLE (can_assign boolean, revision bigint, assignment text, label text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    assigned uuid;
    eligible uuid;
BEGIN
    -- Reuse the locked result, retention and browser permission checks from 012.
    IF NOT EXISTS (SELECT FROM studio.summary_limits l
                   WHERE (l.org,l.project,l.environment)=(tenant,proj,env) AND l.assignments)
      OR NOT EXISTS (SELECT FROM studio.job_review(token,tenant,proj,env,job,original,NULL,NULL))
    THEN RETURN; END IF;
    can_assign := studio.request_access(token,false,tenant,proj,env,'access.manage',false);
    SELECT r.reviewer,r.revision INTO assigned,revision FROM studio.job_assignments r WHERE r.job_id=job;
    revision := COALESCE(revision,0);
    IF previous IS NOT NULL AND (NOT can_assign OR previous<>revision) THEN RETURN; END IF;

    -- Check the saved account again on reads. A label alone never grants access.
    SELECT a.handle,a.label INTO eligible,label FROM studio.accounts a
        WHERE a.org=tenant AND (CASE WHEN previous IS NULL THEN a.handle=assigned ELSE a.label=target END)
          AND EXISTS (SELECT FROM studio.passkeys k WHERE k.handle=a.handle)
          AND studio.allowed(a.principal,tenant,proj,env,'project.read')
          AND studio.allowed(a.principal,tenant,proj,env,'evidence.read')
          AND studio.allowed(a.principal,tenant,proj,env,'evaluation.grade');
    IF previous IS NOT NULL THEN
        IF target IS NOT NULL AND eligible IS NULL THEN RETURN; END IF;
        IF previous=0 THEN
            INSERT INTO studio.job_assignments AS r VALUES (job,1,eligible)
                ON CONFLICT DO NOTHING RETURNING r.revision INTO revision;
        ELSE
            UPDATE studio.job_assignments r SET reviewer=eligible
                WHERE r.job_id=job AND r.revision=previous RETURNING r.revision INTO revision;
        END IF;
        IF NOT FOUND THEN RETURN; END IF;
        assigned := eligible;
    END IF;
    assignment := CASE
        WHEN assigned IS NULL THEN 'unassigned'
        WHEN eligible IS NULL THEN 'unavailable'
        WHEN EXISTS (SELECT FROM studio.sessions s JOIN studio.passkeys k USING (credential)
                     WHERE s.digest=token AND k.handle=assigned) THEN 'mine'
        ELSE 'other' END;
    IF NOT can_assign THEN label := NULL; END IF;
    RETURN NEXT;
END $$;
REVOKE ALL ON FUNCTION studio.review_assignment FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.review_assignment TO :"runtime";
COMMIT;
