---
title: Store encrypted team project versions
description: Publish a reviewed Studio project, compare revisions and recover a previous version without replacing a workspace.
---

Use the operator CLI to keep encrypted, versioned copies of a project definition in the team database. Each organization, project and environment has its own version sequence. Git remains the source for editing. This exercise does not upload credentials, evidence, recordings or any other workspace files. Only operators can export source. You can enable a [read-only catalog](#show-the-published-catalog) separately.

## Prepare a key and database

Start with the [team preview database](/agent-studio/reference/passkeys/#prepare-a-test-team). In `psql` as the original schema owner, apply `\i team/004_project_versions.sql` once from the checkout. No runtime grants are needed. Use the operator service file, the team extra and a protected location outside Git and all Studio workspaces.

```sh
export PGSERVICEFILE="$HOME/.studio-operator.conf"
private=$(mktemp -d)
studio=.venv/bin/agent-studio
export STUDIO_TEAM_KEY_FILE="$private/clinic.key"
"$studio" team project-key --output "$STUDIO_TEAM_KEY_FILE"
```

This example uses a temporary directory for a disposable database. Keep a durable, separate private backup of each real key before publishing. Use one key per organization and deployment. Select the correct file every time. The first publish establishes the key for that environment. Other environments do not check your choice. A lost key makes affected versions unreadable. Do not point this variable at a local workspace key.

## Publish and verify a version

For [split definitions](/agent-studio/guides/workspaces/#edit-studio-definitions), pass the Git checkout directory as `--source`. Studio publishes the assembled Studio YAML, including its source fingerprint. Verify its revision against the worker’s `project` output. Provider files and configuration stay in Git. Keep the original checkout to recover individual files and comments. Export returns the combined definition.

Start with the single-file fictional scheduling example. Review the **entire** source first, including comments. Never include secrets or customer data. The command preserves the exact file, including comments and line endings.

```sh
cp src/agent_studio/studio.yaml "$private/example.yaml"
"$studio" team publish clinic booking sandbox --source "$private/example.yaml" --expected 0
"$studio" team export clinic booking sandbox --output "$private/first.yaml"
cmp "$private/example.yaml" "$private/first.yaml"
```

The first two Studio commands should print version 1 and the same revision. Expect no output from `cmp`. Export writes a new private plaintext file and never overwrites an existing path. A revision follows the local editor’s text comparison, which normalizes line endings. Version numbers track byte changes.

## Recover a previous definition

```sh
printf '\n# Test version two\n' >> "$private/example.yaml"
"$studio" team publish clinic booking sandbox --source "$private/example.yaml" --expected 1
"$studio" team export clinic booking sandbox --version 1 --output "$private/recovered.yaml"
cmp "$private/first.yaml" "$private/recovered.yaml"
```

Expect version 2 for the change and version 1 for the recovery. Review the recovered file before copying it into a workspace. To make the recovered definition current, publish it with `--expected 2`. That creates version 3 and retains version 2.

- Use `--expected 0` only for a new environment. A retry of an identical publish with the same expected version returns the saved version. If another writer changed the project, export the latest version to a new file and compare before retrying.
- If a commit is unconfirmed, export the latest version before making changes. A verification failure can indicate a different key or damaged data. Check the scope and original key, then test a database backup in isolation. Never discard the original.
- Delete test exports when finished. Keep keys separate from database backups. The preview has no automatic pruning or key rotation. See the [threat model](/agent-studio/reference/threat-model/#team-project-storage).

## Show the published catalog

This optional view gives people and services with `project.read` the latest version, revision, scenario IDs and suite membership. Use it to check which tests are published before comparing versions or [queueing a test for a worker](/agent-studio/reference/team-jobs/). Names, prompts, checks and the YAML file stay out of responses. Use fictional IDs and keep sensitive data out of them.

1. Stop the preview server. As the schema owner in the same test database, grant access to the lookup function once.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\i team/005_project_catalog.sql
```

2. Allow the server to read the organization’s private key only if you trust it to decrypt that organization’s projects. Use a private copy readable only by the server account. Keep the operator database credentials separate. For the single-user lab above, restart with the runtime service file and the path to the same key.

```sh
PGSERVICEFILE="$HOME/.studio-runtime.conf" "$studio" team serve \
  --origin https://studio.test:8766 --cert "$HOME/studio.crt" --key "$HOME/studio.key" \
  --project-key "clinic=$STUDIO_TEAM_KEY_FILE"
```

3. [Sign in as Alice](/agent-studio/reference/passkeys/#invite-a-user) and choose **Details** next to **booking / sandbox**. Check that the booking suite lists `reschedule` and `confirm`. Compare the revision with the latest operator export. Collapse and reopen the row after a new publication. **Refresh access** closes the details and reloads grants.

Pass one `--project-key organization=path` per enabled organization. The server reads the files at startup. Omitting the flag disables the view even if the operator environment variable is set. To withdraw access, revoke the grant, or restart without the flag to disable all catalog requests for the organization. Already displayed results cannot be recalled.

## Read as a service

Use a current service key from the [rotation exercise](/agent-studio/reference/team-access/#rotate-a-service-key-with-the-cli) before revoking it. The example runner has only `run.start`. To let it read the catalog, add this grant as schema owner.

```sql
INSERT INTO studio.grants VALUES
  ('clinic', '00000000-0000-0000-0000-000000000001', 'viewer', 'booking', 'sandbox');
```

```sh
"$studio" team catalog clinic booking sandbox --origin https://studio.test:8766 --file "$keys/old"
```

Expect a JSON object containing `version`, `revision`, `scenarios` and `suites`. Try `prod` in place of `sandbox` and expect an unavailable error with exit code 2. The [team MCP server](/agent-studio/reference/team-access/#check-a-service-over-https) offers `project_catalog` with `{"organization":"clinic","project":"booking","environment":"sandbox"}`. HTTPS clients use `GET /v1/catalog/clinic/booking/sandbox` with the same bearer header and certificate checks as the permission endpoint. Finish the rotation exercise and remove test grants when done.

For **Project unavailable**, check the current `project.read` permission, published version, organization key and migration. A denied read, missing version, disabled catalog or unverifiable source all return HTTP 404. An inaccessible database or missing lookup function returns 503. Verify an operator export before changing any data.
