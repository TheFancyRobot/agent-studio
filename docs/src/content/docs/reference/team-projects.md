---
title: Store encrypted team project versions
description: Publish a reviewed studio.yaml file, compare revisions and recover a previous version without replacing a workspace.
---

Use the operator CLI to keep encrypted, versioned copies of a project definition in the team database. Each organization, project and environment has its own version sequence. Git remains the source for editing. This exercise does not upload credentials, evidence, recordings or any other workspace files. The runtime, browser and agents have no access to these copies.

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

Start with the fictional scheduling example. Review the **entire** source first, including comments. Never include secrets or customer data. The command preserves the exact file, including comments and line endings.

```sh
cp src/agent_studio/studio.yaml "$private/example.yaml"
"$studio" team publish clinic booking sandbox --source "$private/example.yaml" --expected 0
"$studio" team export clinic booking sandbox --output "$private/first.yaml"
cmp "$private/example.yaml" "$private/first.yaml"
```

The first two Studio commands should print version 1 and the same revision. Expect no output from `cmp`. Export writes a new private plaintext file and never overwrites an existing path. A revision follows the local editor’s text comparison, which normalizes line endings. Version numbers track byte changes.

## Recover a previous definition

```sh
printf '\\n# Test version two\\n' >> "$private/example.yaml"
"$studio" team publish clinic booking sandbox --source "$private/example.yaml" --expected 1
"$studio" team export clinic booking sandbox --version 1 --output "$private/recovered.yaml"
cmp "$private/first.yaml" "$private/recovered.yaml"
```

Expect version 2 for the change and version 1 for the recovery. Review the recovered file before copying it into a workspace. To make the recovered definition current, publish it with `--expected 2`. That creates version 3 and retains version 2.

- Use `--expected 0` only for a new environment. A retry of an identical publish with the same expected version returns the saved version. If another writer changed the project, export the latest version to a new file and compare before retrying.
- If a commit is unconfirmed, export the latest version before making changes. A verification failure can indicate a different key or damaged data. Check the scope and original key, then test a database backup in isolation. Never discard the original.
- Delete test exports when finished. Keep keys separate from database backups. The preview has no automatic pruning or key rotation. See the [threat model](/agent-studio/reference/threat-model/#team-project-storage).
