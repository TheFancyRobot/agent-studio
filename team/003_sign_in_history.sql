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
COMMIT;
