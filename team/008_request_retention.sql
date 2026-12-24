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
    WITH policies AS (
        SELECT org,request_days FROM studio.retention_policy
        WHERE request_days IS NOT NULL FOR SHARE SKIP LOCKED
    ), expired AS (
        -- Match request_history_by_org and stop before sorting an entire backlog.
        SELECT batch.id FROM policies p CROSS JOIN LATERAL (
            SELECT h.id,h.occurred_at + p.request_days * interval '24 hours' AS expires_at
            FROM studio.access_history h
            WHERE h.relation='requests' AND h.replacement->>'org'=p.org COLLATE "default"
              AND h.occurred_at < statement_timestamp() - p.request_days * interval '24 hours'
            ORDER BY h.occurred_at LIMIT 1000 FOR UPDATE SKIP LOCKED
        ) batch ORDER BY batch.expires_at,batch.id LIMIT 1000
    )
    DELETE FROM studio.access_history h USING expired WHERE h.id=expired.id;
END;
REVOKE ALL ON FUNCTION studio.prune_expired_requests FROM PUBLIC;
GRANT EXECUTE ON FUNCTION studio.prune_expired_requests TO :"runtime";
COMMIT;
