-- Optional after 001_access.sql. Apply as owner with -v runner=... for a dedicated login.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE TABLE studio.github_policies (
    repository_id text PRIMARY KEY CHECK (repository_id ~ '^[1-9][0-9]{0,19}$'),
    org studio.slug NOT NULL REFERENCES studio.organizations,
    login name NOT NULL UNIQUE,
    enabled boolean NOT NULL DEFAULT false,
    publish_counts boolean NOT NULL DEFAULT false,
    UNIQUE (repository_id,org)
);
CREATE TABLE studio.github_receipts (
    repository_id text,
    org studio.slug NOT NULL,
    retry_key bytea CHECK (octet_length(retry_key)=32),
    approval bytea NOT NULL CHECK (octet_length(approval)=32),
    ticket uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    claimed_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    exit_code integer CHECK (exit_code BETWEEN 0 AND 2),
    passed integer CHECK (passed BETWEEN 0 AND 100),
    failed integer CHECK (failed BETWEEN 0 AND 100),
    incomplete integer CHECK (incomplete BETWEEN 0 AND 100),
    PRIMARY KEY (repository_id,retry_key),
    FOREIGN KEY (repository_id,org) REFERENCES studio.github_policies (repository_id,org),
    CHECK (num_nonnulls(passed,failed,incomplete) IN (0,3)),
    CHECK (passed IS NULL OR passed+failed+incomplete BETWEEN 1 AND 100)
);
REVOKE ALL ON studio.github_policies,studio.github_receipts FROM PUBLIC;

-- Only a fresh insert can return the ticket that authorizes the terminal write.
CREATE FUNCTION studio.claim_github_check(tenant text, repo text, retry bytea, fingerprint bytea)
RETURNS TABLE (claim uuid, code integer, n_passed integer, n_failed integer, n_incomplete integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    allowed_counts boolean;
    issued uuid;
BEGIN
    SELECT p.publish_counts INTO allowed_counts FROM studio.github_policies p
        WHERE p.repository_id=repo AND p.org=tenant AND p.login=session_user AND p.enabled FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;
    INSERT INTO studio.github_receipts (repository_id,org,retry_key,approval)
        VALUES (repo,tenant,retry,fingerprint)
        ON CONFLICT (repository_id,retry_key) DO NOTHING RETURNING ticket INTO issued;
    RETURN QUERY SELECT issued,r.exit_code,
            CASE WHEN allowed_counts THEN r.passed END,
            CASE WHEN allowed_counts THEN r.failed END,
            CASE WHEN allowed_counts THEN r.incomplete END
        FROM studio.github_receipts r
        WHERE r.repository_id=repo AND r.org=tenant AND r.retry_key=retry AND r.approval=fingerprint;
END $$;

CREATE FUNCTION studio.finish_github_check(claim uuid, code integer, n_passed integer,
                                           n_failed integer, n_incomplete integer)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    WITH policy AS (
        SELECT org,repository_id,publish_counts FROM studio.github_policies
        WHERE login=session_user AND enabled FOR SHARE
    )
    UPDATE studio.github_receipts r SET exit_code=code,
        passed=CASE WHEN p.publish_counts THEN n_passed END,
        failed=CASE WHEN p.publish_counts THEN n_failed END,
        incomplete=CASE WHEN p.publish_counts THEN n_incomplete END
    FROM policy p
    WHERE (p.org,p.repository_id)=(r.org,r.repository_id)
      AND r.ticket=claim AND r.exit_code IS NULL AND code IS NOT NULL
    RETURNING r.passed IS NOT NULL;
END;
REVOKE ALL ON FUNCTION studio.claim_github_check,studio.finish_github_check FROM PUBLIC;
GRANT USAGE ON SCHEMA studio TO :"runner";
GRANT EXECUTE ON FUNCTION studio.claim_github_check,studio.finish_github_check TO :"runner";
COMMIT;
