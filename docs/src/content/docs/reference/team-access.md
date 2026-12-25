---
title: Test team permissions
description: Check organization, project and environment boundaries in an isolated PostgreSQL database.
---

This developer preview lets you test the permission rules for the planned team server. The local app, CLI, REST API and MCP still run as one trusted user. They do **not** enforce these rules. Keep Agent Studio on loopback. Do not import workspace data or expose the database to clients.

## Run the isolation checks

From a checkout with Docker running, use `uv sync --locked --extra voice --extra livekit` followed by `./scripts/test-team.sh`. The first run pulls a pinned PostgreSQL 19.0 image. The script creates a disposable cluster with no network, runs the access migration as a non-superuser and checks two fictional organizations with matching project and environment names. It removes the container on exit.

Expect **Team permission checks passed.** If startup fails, check Docker access and available memory. If an assertion fails, read the printed SQL context and rerun the script in a fresh checkout. No local database or workspace needs to be reset.

## Try a grant

For interactive experiments, use an empty, disposable PostgreSQL 19 database and a dedicated non-superuser owner with database CREATE permission. In `psql` from the repository root, apply the schema once. This example uses a fictional, internal service account ID.

```sql
\set ON_ERROR_STOP on
\i team/001_access.sql
SELECT studio.create_organization('clinic');
INSERT INTO studio.projects VALUES ('clinic', 'booking');
INSERT INTO studio.environments VALUES
  ('clinic', 'booking', 'sandbox'), ('clinic', 'booking', 'prod');
INSERT INTO studio.principals (org, id, kind)
  VALUES ('clinic', '00000000-0000-0000-0000-000000000001', 'service');
INSERT INTO studio.roles VALUES ('clinic', 'runner', '{run.start}');
INSERT INTO studio.grants VALUES
  ('clinic', '00000000-0000-0000-0000-000000000001', 'runner', 'booking', 'sandbox');
SELECT environment,
       studio.allowed('00000000-0000-0000-0000-000000000001',
                      org, project, environment, 'run.start') AS can_start
  FROM studio.environments
 WHERE org = 'clinic' AND project = 'booking';
```

Only `sandbox` should return true. Try `evidence.read` in the same query. Both rows should return false. Disable the principal below and repeat the first query in a new transaction. Both environments should deny the request.

```sql
UPDATE studio.principals SET disabled = true
 WHERE org = 'clinic' AND id = '00000000-0000-0000-0000-000000000001';
```

Disabling a principal retains the grants. Re-enabling restores them. Delete the specific grant to remove that access permanently.

## Rotate a service key with the CLI

This operator command uses `psql` directly. It is separate from Studio’s local server, web app and MCP tools. Use it only to test database permissions. The local app cannot accept this key.

1. Use a checkout with the CLI installed and PostgreSQL 19’s [psql](https://www.postgresql.org/docs/current/app-psql.html) on your path. Keep the disposable database above. Re-enable the test service with `UPDATE studio.principals SET disabled = false WHERE org = 'clinic' AND id = '00000000-0000-0000-0000-000000000001';`.
2. Add a dedicated [PostgreSQL service](https://www.postgresql.org/docs/current/libpq-pgservice.html) to your private service file, typically `~/.pg_service.conf`. Replace the local socket directory, database and schema owner below. Keep credentials out of the checkout and use a [private password file](https://www.postgresql.org/docs/current/libpq-pgpass.html) if needed. The command does not prompt for passwords.
3. Verify `psql -X -w -d service=agent-studio -c 'SELECT current_database(), current_user'` selects the disposable database. An operator can issue and revoke keys. An account limited to schema usage and execution of `studio.service_allowed` can only check them. Select a different service file with `PGSERVICEFILE` when switching accounts.

```ini
[agent-studio]
host=/var/run/postgresql
dbname=studio_lab
user=provisioner
```

Create a private directory outside Git and all workspaces. Issue a key, verify it and issue a replacement **before** revoking the first. The command prints the key ID. Keep the ID for revocation. The secret goes into the new owner-only file. Never print it or commit it.

```sh
keys=$(mktemp -d)
service=00000000-0000-0000-0000-000000000001
studio=.venv/bin/agent-studio
first=$("$studio" team-key issue clinic "$service" --hours 1 --output "$keys/old")
"$studio" team-key check clinic booking sandbox run.start --file "$keys/old"
second=$("$studio" team-key issue clinic "$service" --output "$keys/new")
"$studio" team-key check clinic booking sandbox run.start --file "$keys/new"
```

Stop if either check does not say **Allowed**. Once both pass, run this block in the same shell. It revokes the old key and expects **Denied** (exit 1). Only that result lets the replacement check proceed.

```sh
(
  "$studio" team-key revoke clinic "$first" || exit 2
  old_result=0
  "$studio" team-key check clinic booking sandbox run.start --file "$keys/old" || old_result=$?
  if [ "$old_result" -ne 1 ]; then
    echo "Expected the revoked key to be denied. Stop and inspect the registration." >&2
    exit 2
  fi
  "$studio" team-key check clinic booking sandbox run.start --file "$keys/new" || exit 2
  "$studio" team-key revoke clinic "$second"
)
```

Expect **Allowed** (exit 0) for the replacement. Exit 2 means invalid input or an unavailable check. Stop on any unexpected result. The last command revokes the replacement after the exercise. If the block stops early, check both IDs and revoke any remaining test keys before removing both files from the private directory.

- Keys expire after 24 hours by default. Choose a shorter test window with `--hours` (1 to 8760). Files are never overwritten. Keep each in a private directory and use a regular owner-only file without symlinks.
- If registration fails after the file is created, keep the reported ID. If interrupted, recover the ID offline with `"$studio" team-key id --file "$keys/old"` for the original key or use the replacement file. This reads the ID without displaying the secret or confirming registration. Check the service account, connection and database permissions. Confirm the registration state in `studio.service_keys` by organization and ID, revoke any registered key, then remove the file. Retry with a new path. A timeout can leave the commit status uncertain.
- The command sends the SHA-256 digest to the configured database through the client’s standard input. Restrict access to the database, connection configuration, SQL logs, error logs and backups. They can contain this sensitive digest. Never send credentials through an untrusted database service.

## Check a service over HTTPS

Use the separate [team sign-in server](/agent-studio/reference/passkeys/#prepare-a-test-team). If upgrading from the first passkey preview, follow the [history upgrade instructions](/agent-studio/reference/passkeys/#inspect-sign-in-history). New installs already get the grant from `team/runtime.sql`. Keep operator credentials out of the service client.

In the [rotation exercise](#rotate-a-service-key-with-the-cli), pause after issuing the first key and before revoking it. Adjust the hostname and port to match your trusted team server. Use a certificate trusted by the client, or append `--ca /private/path/to/test-ca.pem` for a private trust root. Never send the key to a server supplied by an agent or scenario.

```sh
"$studio" team check clinic booking sandbox run.start \
  --origin https://studio.test:8766 --file "$keys/old"
"$studio" team check clinic booking prod run.start \
  --origin https://studio.test:8766 --file "$keys/old"
```

Expect **Allowed** (exit 0) for sandbox and **Denied** (exit 1) for prod. This checks the permission at the time of the request. It cannot launch a run. A revoked or expired key returns **Denied** even for sandbox. Exit 2 means the check was unavailable or invalid. Confirm the origin, certificate, runtime grant and key file permissions. Never treat an error as authorization.

For an automated agent, launch the separate stdio MCP server with a trusted configuration.

```sh
"$studio" team mcp --origin https://studio.test:8766 --file "$keys/old"
```

Call `check_access` with `{"organization":"clinic","project":"booking","environment":"sandbox","permission":"run.start"}`. Expect `true`. The tool rereads the private file on every request. Finish the rotation exercise before removing the files. Restart the client with the replacement path when rotating. The second tool, `project_catalog`, requires [catalog setup](/agent-studio/reference/team-projects/#show-the-published-catalog) and project read access. For shared execution, see the [team job tools](/agent-studio/reference/team-jobs/#submit-from-a-service). The local workspace MCP command remains separate.

A custom HTTPS client can send `GET /v1/access/clinic/booking/sandbox/run.start` with one `Authorization: Bearer <service-key>` header. Read the actual key from protected storage. Send no cookies or Origin header. Disable redirect following and header logging. A successful check returns HTTP 200 and a JSON boolean. Malformed authentication returns 401. A database outage returns 503. Restrict the endpoint to trusted clients.

## Inspect permission changes

As the schema owner, look for the account change you just made.

```sql
SELECT occurred_at, login, previous, replacement
  FROM studio.access_history
 WHERE relation = 'principals' AND operation = 'UPDATE'
   AND replacement->>'org' = 'clinic'
 ORDER BY id DESC;
```

Check that `disabled` changed from false to true. The operator-only history includes inserts, updates and deletes on principals, roles, grants and service key metadata. It records the database session login, which may be shared. It contains internal IDs and scope names. Protect this data and its backups. Table truncation and rolled-back changes are outside this history. A privileged owner can alter it.

## Inspect request decisions

As the operator, use the internal ID of the service from the rotation exercise, or substitute a team member’s ID.

```sh
"$studio" team history clinic 00000000-0000-0000-0000-000000000001 --requests
```

After the two HTTPS checks, expect the newest entry to say `denied` for prod and the previous one to say `allowed` for sandbox. Results show up to 100 decisions in descending database ID order. The caller’s credential determines the organization. A cross-organization or unknown scope omits project and environment. Unknown permission strings are omitted. Missing, expired and revoked credentials produce no request entry.

The history covers team HTTPS service permission checks and [catalog lookups](/agent-studio/reference/team-projects/#show-the-published-catalog) for configured organizations. With the [queue](/agent-studio/reference/team-jobs/) enabled, the server also records permission checks when loading the queue or acting on a job. An allowed lookup confirms permission. Publication, decryption or delivery can still fail. Looking up an environment list, checking a key directly with `team-key`, and reading this log do not add entries. See [sign-in history](/agent-studio/reference/passkeys/#inspect-sign-in-history) for account events.

## Limit request history

By default the database retains decisions until an operator removes them. Select a date consistent with your organization’s policy and review the count first. These examples use a fixed date for a disposable test database.

```sh
"$studio" team prune-requests clinic --before 2001-01-01
```

Expect `Would delete 0 request decisions for clinic` on a new database. The cutoff excludes midnight UTC at the start of that date and every later event. Future dates are rejected. After checking the organization, cutoff and backup, add `--apply` to delete matching request decisions permanently. This runs a fresh query. After a connection failure, repeat the preview to confirm what remains. Account and grant history, published projects, other organizations and backups are untouched.

## Apply a retention policy

Automatic cleanup is off by default. Test on a disposable database first. As schema owner, after migration 003, set the actual server login and apply migration 008 once from the checkout in `psql`. For a server with `--jobs`, also apply [migration 009](/agent-studio/reference/team-jobs/#clear-expired-summaries) after 007 and 008.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\i team/008_request_retention.sql
SELECT count(*) FROM studio.access_history
 WHERE relation='requests' AND replacement->>'org'='clinic'
 AND occurred_at < statement_timestamp() - interval '720 hours';
```

The example keeps 30 periods of 24 hours. Check that count, organization, policy and a restorable backup before proceeding. Deletion is permanent and includes existing rows. To allow cleanup for this organization only, run the following as schema owner.

```sql
INSERT INTO studio.retention_policy (org, request_days) VALUES ('clinic', 30)
  ON CONFLICT (org) DO UPDATE SET request_days=excluded.request_days;
```

Append `--retention` to the [team server command](/agent-studio/reference/passkeys/#prepare-a-test-team). On startup and a minute after each pass, the server removes up to 1,000 eligible request decisions across all configured organizations. The runtime can invoke the database function as soon as the policy exists. It cannot choose a cutoff, read the history or change the policy. Unconfigured organizations keep their data.

Repeat the count to check progress. Locked rows and policies wait for a later pass. If you see `Team request cleanup failed`, verify the migration, server role, database connection and query timeouts. The next pass retries automatically. Monitor counts per organization. The earliest expired records go first across organizations. A large backlog can take several passes. For repeated timeouts, check the request history index and use the [manual preview](#limit-request-history) with a small date range before applying a catch-up deletion.

To stop deleting request history, set `request_days=NULL` for that organization. Allowed periods are 1 to 3,650 days. Removing the flag stops future scheduled passes on that server. A pass in progress can still commit. Account, grant and session history, operator logs, worker data and backups need separate retention policies.

## Check rotation and revocation

The Docker exercise registers two fictional service key fingerprints for the same service account. It revokes the old one, checks that only the replacement still works and confirms an expired key cannot start a run. The same principal ID in a second organization cannot use the first organization’s key. A user principal cannot hold a service key.

The schema stores a unique 32-byte SHA-256 digest, key ID, organization, principal ID, expiry and optional revocation time. The permission history omits the digest. Treat digests as sensitive because the internal database check accepts them directly. The fixed test inputs are public. Never deploy them.

In the disposable database, revoke an individual key by its ID and organization. Replace the sample IDs with the internal identifiers for your test. A row count of zero means no active matching key was changed.

```sql
UPDATE studio.service_keys SET revoked_at = clock_timestamp()
 WHERE org = 'clinic' AND id = '00000000-0000-0000-0000-000000000002'
   AND revoked_at IS NULL;
```

Check in a new transaction after commit. The decision uses the [start time of the statement](https://www.postgresql.org/docs/current/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT) for expiry. Revocation does not stop work already in progress. Disabling and re-enabling a principal restores unexpired, unrevoked keys. Revoke compromised keys individually before re-enabling access.

Drop the disposable database after testing. Reapplying the migration to an existing schema fails and leaves the existing tables intact.

## Understand a decision

Each organization starts with four roles. Roles can be edited within an organization. A user or service can hold multiple grants. Any matching grant can allow a request.

| Role | Initial permissions |
| --- | --- |
| viewer | Read project settings |
| reviewer | Read project settings and evidence, grade evaluations |
| tester | Read project settings and evidence, start and cancel runs |
| admin | All seven permissions, including sharing evidence and managing access |

A grant with both project and environment omitted covers the organization, including future projects. A project grant with no environment covers all its environments. A grant with an environment must include its project. Always pass a specific, existing environment to `studio.allowed`. Missing scopes, unknown permissions and disabled principals deny access.

The schema owner controls provisioning. Keep that credential private. The [permission function](https://www.postgresql.org/docs/current/sql-createfunction.html#SQL-CREATEFUNCTION-SECURITY) trusts the caller to supply a verified principal and organization. A UUID alone proves nothing about identity. No application login receives privileges during installation. The test harness gives a separate checker access only to `studio.service_allowed`. It verifies that the checker cannot supply an arbitrary actor ID to `studio.allowed`, read grants, service keys or history, or create organizations. Only a trusted service may compute the digest from a high-entropy token. Never accept a digest from a client as proof of possession.

The separate [team sign-in preview](/agent-studio/reference/passkeys/) uses passkeys and revocable sessions to list accessible environments. The optional [queue](/agent-studio/reference/team-jobs/) checks job permissions. For [shared result reviews](/agent-studio/reference/team-jobs/#review-a-shared-result), the browser needs both `project.read` and `evidence.read` to see decisions and also `evaluation.grade` to record them. The reviewer role has no default permission to start a run. Evidence policies and auditing of unauthenticated requests remain open. See the [threat model](/agent-studio/reference/threat-model/) before planning a deployment.

When [reviewer assignment](/agent-studio/reference/team-jobs/#assign-a-reviewer) is enabled, both read permissions and `access.manage` let a signed-in coordinator assign an enrolled reviewer in that environment. Assignment gives the recipient no new permissions. The reviewer can still grade without an assignment.
