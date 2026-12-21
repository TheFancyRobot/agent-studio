-- Apply after 001_access.sql as the same owner. Grant runtime access separately.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE TABLE studio.accounts (
    handle uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org studio.slug NOT NULL,
    principal uuid NOT NULL,
    kind text GENERATED ALWAYS AS ('user'::text) STORED,
    label studio.slug NOT NULL,
    invitation bytea UNIQUE CHECK (octet_length(invitation) = 32),
    expires_at timestamptz,
    UNIQUE (org, principal),
    UNIQUE (org, label),
    FOREIGN KEY (org, principal, kind) REFERENCES studio.principals (org, id, kind)
);
CREATE TABLE studio.passkeys (
    credential bytea PRIMARY KEY CHECK (octet_length(credential) BETWEEN 1 AND 1023),
    handle uuid NOT NULL REFERENCES studio.accounts ON DELETE CASCADE,
    public_key bytea NOT NULL,
    backup_eligible boolean NOT NULL,
    counter bigint NOT NULL CHECK (counter BETWEEN 0 AND 4294967295)
);
CREATE TABLE studio.sessions (
    digest bytea PRIMARY KEY CHECK (octet_length(digest) = 32),
    credential bytea NOT NULL REFERENCES studio.passkeys ON DELETE CASCADE,
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '8 hours')
);
CREATE INDEX ON studio.sessions (expires_at);
CREATE INDEX ON studio.sessions (credential);
CREATE INDEX ON studio.passkeys (handle);

-- Serialize changes with registration and sign-in. Re-enabling never restores sessions.
CREATE FUNCTION studio.end_sessions() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE studio.accounts SET invitation = NULL, expires_at = NULL
      WHERE org = NEW.org AND principal = NEW.id;
    DELETE FROM studio.sessions s USING studio.passkeys k, studio.accounts a
      WHERE s.credential = k.credential AND k.handle = a.handle
        AND a.org = NEW.org AND a.principal = NEW.id;
    RETURN NULL;
END $$;
CREATE TRIGGER end_sessions AFTER UPDATE OF disabled ON studio.principals
    FOR EACH ROW WHEN (NEW.disabled AND NEW.kind = 'user') EXECUTE FUNCTION studio.end_sessions();

-- Runtime may consume an invitation, never issue one or choose the account for a new key.
CREATE FUNCTION studio.enroll(token bytea, account uuid, key_id bytea, material bytea, eligible boolean, count_ bigint)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE studio.accounts a SET invitation = NULL, expires_at = NULL
    FROM studio.principals p
    WHERE a.handle = account AND a.invitation = token AND a.expires_at > clock_timestamp()
      AND (p.org,p.id) = (a.org,a.principal) AND NOT p.disabled;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO studio.passkeys VALUES (key_id, account, material, eligible, count_);
    RETURN true;
END $$;

CREATE FUNCTION studio.invited(token bytea) RETURNS TABLE (handle uuid, name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT a.handle, a.label || '@' || a.org FROM studio.accounts a
    JOIN studio.principals p ON (p.org,p.id) = (a.org,a.principal)
    WHERE a.invitation = token AND a.expires_at > statement_timestamp() AND NOT p.disabled;
END;

CREATE FUNCTION studio.start_session(account uuid, key_id bytea, previous bigint,
    next_count bigint, token bytea) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM FROM studio.accounts a JOIN studio.principals p
      ON (p.org,p.id) = (a.org,a.principal)
      WHERE a.handle = account AND NOT p.disabled FOR SHARE OF p;
    IF NOT FOUND THEN RETURN false; END IF;
    UPDATE studio.passkeys SET counter = next_count
      WHERE handle = account AND credential = key_id AND counter = previous;
    IF NOT FOUND THEN RETURN false; END IF;
    DELETE FROM studio.sessions WHERE expires_at <= statement_timestamp();
    INSERT INTO studio.sessions (digest, credential) VALUES (token, key_id);
    RETURN true;
END $$;

CREATE FUNCTION studio.sign_out(token bytea) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    DELETE FROM studio.sessions WHERE digest = token;
END;

CREATE FUNCTION studio.visible_scopes(token bytea) RETURNS TABLE (
    org text, label text, project text, environment text
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT a.org::text, a.label::text, e.project::text, e.environment::text
    FROM studio.sessions s JOIN studio.passkeys k USING (credential)
    JOIN studio.accounts a USING (handle)
    JOIN studio.principals p ON (p.org,p.id) = (a.org,a.principal)
    LEFT JOIN studio.environments e ON a.org = e.org
      AND studio.allowed(p.id, p.org, e.project, e.environment, 'project.read')
    WHERE s.digest = token AND s.expires_at > statement_timestamp() AND NOT p.disabled
    ORDER BY e.project, e.environment;
END;

REVOKE ALL ON studio.accounts, studio.passkeys, studio.sessions FROM PUBLIC;
REVOKE ALL ON FUNCTION studio.enroll, studio.visible_scopes, studio.end_sessions,
    studio.invited, studio.start_session, studio.sign_out FROM PUBLIC;
COMMIT;
