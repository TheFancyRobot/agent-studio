#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
image=postgres:19.0@sha256:f8f9045d6c44914ba11f543c384de341695e210d2af440c6b82a409de20a80c6
# A one-use cluster with no TCP listener or persistent data volume.
container=$(docker run --rm -d --network none --tmpfs /var/lib/postgresql \
    -e POSTGRES_HOST_AUTH_METHOD=trust "$image" -c listen_addresses=)
trap 'docker stop -t 2 "$container" >/dev/null' EXIT
tries=0
until docker exec "$container" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres' >/dev/null; do
    tries=$((tries+1))
    if [ "$tries" -ge 60 ]; then echo "PostgreSQL did not start" >&2; exit 1; fi
    sleep 1
done
run_sql() {
    docker exec -i "$container" psql -X -v ON_ERROR_STOP=1 -U "$1" -d postgres
}
run_sql postgres <<'SQL'
CREATE ROLE provisioner LOGIN;
GRANT CREATE ON DATABASE postgres TO provisioner;
CREATE ROLE checker LOGIN;
CREATE ROLE outsider LOGIN;
SQL
run_sql provisioner <team/001_access.sql
run_sql provisioner <tests/team.sql
run_sql checker <<'SQL'
SET plpgsql.check_asserts = on;
DO $$
BEGIN
    ASSERT studio.service_allowed(sha256('replacement'), 'north','demo','dev','run.start');
    ASSERT NOT studio.service_allowed(sha256('first'), 'north','demo','dev','run.start');
    ASSERT NOT has_function_privilege('studio.allowed(uuid,text,text,text,text)', 'EXECUTE');
    ASSERT NOT has_table_privilege('studio.service_keys', 'SELECT,INSERT,UPDATE,DELETE');
    ASSERT NOT has_function_privilege('studio.create_organization(studio.slug)', 'EXECUTE');
    ASSERT NOT has_table_privilege('studio.access_history', 'SELECT,INSERT,UPDATE,DELETE');
    ASSERT NOT has_table_privilege('studio.grants', 'SELECT,INSERT,UPDATE,DELETE');
    ASSERT NOT has_schema_privilege('outsider', 'studio', 'USAGE');
    ASSERT NOT has_function_privilege('outsider','studio.service_allowed(bytea,text,text,text,text)', 'EXECUTE');
END $$;
SQL
# Run the operator CLI against the same cluster, using the image's psql client.
export STUDIO_TEST_CONTAINER="$container"
.venv/bin/python -m pytest -q tests/test_team_keys.py -k postgres
echo 'Team permission checks passed.'
