-- Optional. Run as schema owner with psql -v runtime=... after 004_project_versions.sql.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
CREATE FUNCTION studio.read_project(
    token bytea, is_service boolean, tenant text, target_project text, target_environment text
) RETURNS TABLE (version bigint, nonce bytea, ciphertext bytea)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF studio.request_access(token,is_service,tenant,target_project,target_environment,'project.read',true) THEN
        RETURN QUERY SELECT v.version, v.nonce, v.ciphertext FROM studio.project_versions v
        WHERE (v.org,v.project,v.environment) = (tenant,target_project,target_environment)
        ORDER BY v.version DESC LIMIT 1;
    END IF;
END $$;
REVOKE ALL ON FUNCTION studio.read_project FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.read_project TO :"runtime";
COMMIT;
