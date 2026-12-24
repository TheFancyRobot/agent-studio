-- Optional. Apply once after 003_access_history.sql as schema owner with -v runtime=...
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE TABLE studio.retention_policy (
    org studio.slug PRIMARY KEY REFERENCES studio.organizations,
    request_days integer CHECK (request_days BETWEEN 1 AND 3650),
    clear_expired_summaries boolean NOT NULL DEFAULT false
);
REVOKE ALL ON studio.retention_policy FROM PUBLIC;

-- The runtime cannot supply a tenant or a cutoff. Skip policies under revision.
CREATE FUNCTION studio.prune_expired_requests() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    WITH expired AS (
        SELECT h.id FROM studio.access_history h
        JOIN studio.retention_policy p ON p.org=h.replacement->>'org'
        WHERE h.relation='requests'
          AND h.occurred_at < statement_timestamp() - p.request_days * interval '24 hours'
        ORDER BY h.occurred_at,h.id LIMIT 1000
        FOR UPDATE OF h SKIP LOCKED FOR SHARE OF p SKIP LOCKED
    )
    DELETE FROM studio.access_history h USING expired WHERE h.id=expired.id;
END;
REVOKE ALL ON FUNCTION studio.prune_expired_requests FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.prune_expired_requests TO :"runtime";
COMMIT;
