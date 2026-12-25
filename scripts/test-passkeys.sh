#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
lab=$(mktemp -d)
container=
cleanup() {
    rm -rf "$lab"
    if [ -n "$container" ]; then
        docker stop -t 2 "$container" >/dev/null || echo "Check disposable container $container" >&2
    fi
}
trap cleanup EXIT
image=postgres:19.0@sha256:f8f9045d6c44914ba11f543c384de341695e210d2af440c6b82a409de20a80c6
export POSTGRES_PASSWORD="$(openssl rand -hex 32)"
test -n "$POSTGRES_PASSWORD"
container=$(docker run --rm -d -p 127.0.0.1::5432 --tmpfs /var/lib/postgresql \
    -e POSTGRES_PASSWORD "$image")
unset POSTGRES_PASSWORD
tries=0
until docker exec "$container" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres' >/dev/null; do
    tries=$((tries+1))
    if [ "$tries" -ge 60 ]; then echo "PostgreSQL did not start" >&2; exit 1; fi
    sleep 1
done
port=$(docker port "$container" 5432/tcp | cut -d: -f2)
owner=$(openssl rand -hex 32)
runtime=$(openssl rand -hex 32)
worker=$(openssl rand -hex 32)
runner=$(openssl rand -hex 32)
docker exec -i "$container" psql -Xq -v ON_ERROR_STOP=1 -U postgres <<SQL
CREATE ROLE provisioner LOGIN PASSWORD '$owner';
GRANT CREATE ON DATABASE postgres TO provisioner;
CREATE ROLE runtime LOGIN PASSWORD '$runtime';
CREATE ROLE worker LOGIN PASSWORD '$worker';
CREATE ROLE runner LOGIN PASSWORD '$runner';
SQL
export PGSERVICEFILE="$lab/services"
for service in agent-studio agent-studio-team agent-studio-worker agent-studio-actions; do
    if [ "$service" = agent-studio ]; then user=provisioner; password=$owner
    elif [ "$service" = agent-studio-worker ]; then user=worker; password=$worker
    elif [ "$service" = agent-studio-actions ]; then user=runner; password=$runner
    else user=runtime; password=$runtime; fi
    cat >>"$PGSERVICEFILE" <<EOF
[$service]
host=127.0.0.1
port=$port
user=$user
password=$password
dbname=postgres
EOF
done
for file in team/001_access.sql team/002_passkeys.sql team/003_access_history.sql \
    team/004_project_versions.sql team/runtime.sql team/005_project_catalog.sql team/006_jobs.sql team/007_job_preview.sql \
    team/008_request_retention.sql team/009_summary_retention.sql team/010_summary_limits.sql team/011_github_receipts.sql \
    team/012_job_reviews.sql team/013_job_traces.sql team/014_review_assignments.sql; do
    docker exec -i "$container" psql -Xq -v ON_ERROR_STOP=1 -v runtime=runtime -v worker=worker -v runner=runner -U provisioner -d postgres <"$file"
done
STUDIO_PASSKEY_LAB="$lab" .venv/bin/python -m pytest -q tests/test_passkeys.py tests/test_team_projects.py tests/test_team_checks.py
