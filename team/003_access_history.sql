-- Apply once as the schema owner after 002_passkeys.sql.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

-- Share the existing operator-only log. Never serialize a credential or token row.
CREATE FUNCTION studio.record_sign_in_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    identity_fields jsonb;
    event text;
BEGIN
    IF TG_TABLE_NAME = 'accounts' THEN
        IF TG_OP = 'DELETE' THEN
            event := 'reset';
            identity_fields := jsonb_build_object('org', OLD.org, 'principal', OLD.principal);
        ELSE
            IF NEW.invitation IS NULL THEN RETURN NULL; END IF;
            event := 'invited';
            identity_fields := jsonb_build_object('org', NEW.org, 'principal', NEW.principal);
        END IF;
    ELSIF TG_TABLE_NAME = 'passkeys' THEN
        event := 'enrolled';
        SELECT jsonb_build_object('org', a.org, 'principal', a.principal)
          INTO STRICT identity_fields FROM studio.accounts a WHERE a.handle = NEW.handle;
    ELSE
        IF TG_OP = 'INSERT' THEN
            event := 'signed_in';
        ELSE
            event := 'session_removed';
        END IF;
        SELECT jsonb_build_object('org', a.org, 'principal', a.principal)
          INTO identity_fields FROM studio.accounts a JOIN studio.passkeys k USING (handle)
          WHERE k.credential = COALESCE(NEW.credential, OLD.credential);
        -- A cascading reset has already removed the mapping. Its account event covers all sessions.
        IF identity_fields IS NULL THEN RETURN NULL; END IF;
    END IF;
    INSERT INTO studio.access_history (relation, operation, previous, replacement)
    VALUES (TG_TABLE_NAME, event, CASE WHEN TG_OP = 'DELETE' THEN identity_fields END,
            CASE WHEN TG_OP <> 'DELETE' THEN identity_fields END);
    RETURN NULL;
END $$;

CREATE TRIGGER log_invite AFTER INSERT OR UPDATE OF invitation OR DELETE ON studio.accounts
    FOR EACH ROW EXECUTE FUNCTION studio.record_sign_in_change();
CREATE TRIGGER log_enrollment AFTER INSERT ON studio.passkeys
    FOR EACH ROW EXECUTE FUNCTION studio.record_sign_in_change();
CREATE TRIGGER log_session AFTER INSERT OR DELETE ON studio.sessions
    FOR EACH ROW EXECUTE FUNCTION studio.record_sign_in_change();
REVOKE ALL ON FUNCTION studio.record_sign_in_change FROM PUBLIC;


CREATE FUNCTION studio.request_access(
    token bytea, is_service boolean, tenant text, target_project text, target_environment text,
    action text, catalog boolean
) RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    -- Identify the caller from its credential, never from the requested organization.
    WITH actor AS (
        SELECT k.org, k.principal FROM studio.service_keys k
        WHERE is_service AND k.digest = token AND k.revoked_at IS NULL
          AND k.expires_at > statement_timestamp()
        UNION ALL
        SELECT a.org, a.principal FROM studio.sessions s
        JOIN studio.passkeys k USING (credential)
        JOIN studio.accounts a USING (handle)
        WHERE NOT is_service AND s.digest = token AND s.expires_at > statement_timestamp()
    ), decision AS MATERIALIZED (
        SELECT a.org, a.principal, e.project, e.environment,
               e.org IS NOT NULL AND studio.allowed(a.principal,a.org,e.project,e.environment,action) AS permitted
        FROM actor a LEFT JOIN studio.environments e
          ON a.org = tenant AND (e.org,e.project,e.environment) = (tenant,target_project,target_environment)
    ), logged AS (
        INSERT INTO studio.access_history (relation,operation,replacement)
        SELECT 'requests', CASE WHEN permitted THEN 'allowed' ELSE 'denied' END,
            jsonb_strip_nulls(jsonb_build_object(
                'org',org,'principal',principal,'project',project,'environment',environment,
                'kind',CASE WHEN is_service THEN 'service' ELSE 'user' END,
                'request',CASE WHEN catalog THEN 'catalog' ELSE 'check' END,
                'permission',CASE WHEN action = ANY(enum_range(NULL::studio.permission)::text[])
                                  THEN action END))
        FROM decision
    )
    SELECT COALESCE((SELECT permitted FROM decision),false);
END;
REVOKE ALL ON FUNCTION studio.request_access FROM PUBLIC;

-- Only the service check is directly callable. The catalog always requires project.read.
CREATE FUNCTION studio.check_access(
    token bytea, tenant text, target_project text, target_environment text, action text
) RETURNS boolean LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT studio.request_access(token,true,tenant,target_project,target_environment,action,false);
END;
REVOKE ALL ON FUNCTION studio.check_access FROM PUBLIC;
CREATE INDEX request_history_by_org ON studio.access_history
    ((replacement->>'org'), occurred_at) WHERE relation = 'requests';
COMMIT;
