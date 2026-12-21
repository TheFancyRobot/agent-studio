-- Apply once as a dedicated, non-superuser schema owner in an empty database.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
CREATE SCHEMA studio;
REVOKE ALL ON SCHEMA studio FROM PUBLIC;

CREATE DOMAIN studio.slug AS text COLLATE "C" CHECK (VALUE ~ '^[a-z][a-z0-9_-]{0,62}$');
CREATE TYPE studio.permission AS ENUM (
    'project.read', 'run.start', 'run.cancel', 'evidence.read', 'evidence.share',
    'evaluation.grade', 'access.manage'
);

CREATE TABLE studio.organizations (org studio.slug PRIMARY KEY);
CREATE TABLE studio.projects (
    org studio.slug REFERENCES studio.organizations,
    project studio.slug,
    PRIMARY KEY (org, project)
);
CREATE TABLE studio.environments (
    org studio.slug,
    project studio.slug,
    environment studio.slug,
    PRIMARY KEY (org, project, environment),
    FOREIGN KEY (org, project) REFERENCES studio.projects
);

-- IDs are internal to Studio. Neither email addresses nor provider subjects are IDs.
CREATE TABLE studio.principals (
    org studio.slug REFERENCES studio.organizations,
    id uuid DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('user', 'service')),
    disabled boolean NOT NULL DEFAULT false,
    PRIMARY KEY (org, id),
    UNIQUE (org, id, kind)
);
CREATE TABLE studio.roles (
    org studio.slug REFERENCES studio.organizations,
    role studio.slug,
    permissions studio.permission[] NOT NULL,
    PRIMARY KEY (org, role)
);
CREATE TABLE studio.grants (
    org studio.slug NOT NULL,
    principal uuid NOT NULL,
    role studio.slug NOT NULL,
    project studio.slug,
    environment studio.slug,
    FOREIGN KEY (org, principal) REFERENCES studio.principals,
    FOREIGN KEY (org, role) REFERENCES studio.roles,
    FOREIGN KEY (org, project) REFERENCES studio.projects,
    FOREIGN KEY (org, project, environment) REFERENCES studio.environments,
    CHECK (environment IS NULL OR project IS NOT NULL),
    UNIQUE NULLS NOT DISTINCT (org, principal, role, project, environment)
);

CREATE FUNCTION studio.create_organization(name studio.slug) RETURNS void
LANGUAGE sql
SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    INSERT INTO studio.organizations VALUES (name);
    INSERT INTO studio.roles VALUES
        (name, 'admin', enum_range(NULL::studio.permission)),
        (name, 'tester', '{project.read,run.start,run.cancel,evidence.read}'),
        (name, 'reviewer', '{project.read,evidence.read,evaluation.grade}'),
        (name, 'viewer', '{project.read}');
END;

-- Require a concrete environment even for broader grants. Missing scopes always deny.
CREATE FUNCTION studio.allowed(
    actor uuid, tenant text, target_project text, target_environment text, action text
) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT EXISTS (
        SELECT 1
        FROM studio.principals p
        JOIN studio.grants g ON (g.org, g.principal) = (p.org, p.id)
        JOIN studio.roles r ON (r.org, r.role) = (g.org, g.role)
        JOIN studio.environments e ON e.org = g.org
        WHERE p.id = actor AND NOT p.disabled AND p.org = tenant
          AND e.project = target_project AND e.environment = target_environment
          AND (g.project IS NULL OR g.project = e.project)
          AND (g.environment IS NULL OR g.environment = e.environment)
          AND action = ANY(r.permissions::text[])
    );
END;

-- Trusted service code hashes a high-entropy token before calling the database.
CREATE TABLE studio.service_keys (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org studio.slug NOT NULL,
    principal uuid NOT NULL,
    kind text GENERATED ALWAYS AS ('service'::text) STORED,
    digest bytea NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at)),
    revoked_at timestamptz,
    FOREIGN KEY (org, principal, kind) REFERENCES studio.principals (org, id, kind)
);

CREATE FUNCTION studio.service_allowed(
    fingerprint bytea, tenant text, target_project text, target_environment text, action text
) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT EXISTS (
        SELECT FROM studio.service_keys k
        WHERE k.digest = fingerprint AND k.org = tenant
          AND k.revoked_at IS NULL AND k.expires_at > statement_timestamp()
          AND studio.allowed(k.principal, tenant, target_project, target_environment, action)
    );
END;

-- Provisioning history stays operator-only. Keep future credential fields out of it.
CREATE TABLE studio.access_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    login name NOT NULL DEFAULT session_user,
    relation name NOT NULL,
    operation text NOT NULL,
    previous jsonb,
    replacement jsonb
);

CREATE FUNCTION studio.record_access_change() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    fields text[] := ARRAY['org','id','kind','disabled','principal','role','permissions',
                           'project','environment','expires_at','revoked_at'];
BEGIN
    INSERT INTO studio.access_history (relation, operation, previous, replacement)
    VALUES (TG_TABLE_NAME, TG_OP,
        (SELECT jsonb_object_agg(key, value) FROM jsonb_each(to_jsonb(OLD)) WHERE key = ANY(fields)),
        (SELECT jsonb_object_agg(key, value) FROM jsonb_each(to_jsonb(NEW)) WHERE key = ANY(fields)));
    RETURN NULL;
END $$;

CREATE TRIGGER log_principal AFTER INSERT OR UPDATE OR DELETE ON studio.principals
    FOR EACH ROW EXECUTE FUNCTION studio.record_access_change();
CREATE TRIGGER log_grant AFTER INSERT OR UPDATE OR DELETE ON studio.grants
    FOR EACH ROW EXECUTE FUNCTION studio.record_access_change();
CREATE TRIGGER log_role AFTER INSERT OR UPDATE OR DELETE ON studio.roles
    FOR EACH ROW EXECUTE FUNCTION studio.record_access_change();

CREATE TRIGGER log_service_key AFTER INSERT OR UPDATE OR DELETE ON studio.service_keys
    FOR EACH ROW EXECUTE FUNCTION studio.record_access_change();

REVOKE ALL ON ALL TABLES IN SCHEMA studio FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA studio FROM PUBLIC;
COMMIT;
