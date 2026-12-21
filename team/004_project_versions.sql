-- Run as the schema owner after 003_sign_in_history.sql.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE TABLE studio.project_versions (
    org studio.slug,
    project studio.slug,
    environment studio.slug,
    version bigint CHECK (version > 0),
    saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    login name NOT NULL DEFAULT session_user,
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    ciphertext bytea NOT NULL CHECK (octet_length(ciphertext) BETWEEN 17 AND 1024016),
    PRIMARY KEY (org, project, environment, version),
    FOREIGN KEY (org, project, environment) REFERENCES studio.environments
);
REVOKE ALL ON studio.project_versions FROM PUBLIC;
COMMIT;
