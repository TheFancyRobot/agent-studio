-- Run as schema owner with psql -v runtime=... after creating a dedicated runtime login.
BEGIN;
GRANT USAGE ON SCHEMA studio TO :"runtime";
GRANT SELECT ON studio.passkeys TO :"runtime";
GRANT EXECUTE ON FUNCTION studio.visible_scopes, studio.enroll, studio.invited,
    studio.start_session, studio.sign_out, studio.service_allowed TO :"runtime";
COMMIT;
