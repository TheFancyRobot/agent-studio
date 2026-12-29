---
title: Work with Git repositories
description: Create or open a checkout, run separate Studio services and reconnect private history.
sidebar:
  order: 1
---

A Git workspace pairs a local checkout with private storage on this machine. Commit your test definitions. Keep credentials, run history and recordings in the private store. Reviewing and sharing the repository does not share your evidence.

## Create or open a checkout

Install [Studio and Git](/agent-studio/guides/quickstart/). From the Studio source directory, create a sibling repository and open it.

```sh
.venv/bin/ags init ../customer-service
.venv/bin/ags open ../customer-service
```

Choose a passphrase in the terminal. Open the printed loopback URL. A new repository starts empty unless you add `--examples` to `init`. No commit, push or provider call is part of initialization. Review the files before committing them.

- For a trusted checkout with `studio.config.yml` or `studio.yaml`, skip initialization. Open the checkout root. A fresh clone gets its own private history.
- For a trusted Git repository without a Studio definition, [preview the mapping](#map-an-existing-repository). To start a new project there, `init` adds the configuration and missing ignore rules. It refuses to overwrite a definition or history. Review the resulting Git diff.
- For an existing non-Git workspace, use `serve` as before. Studio keeps the existing evidence in place. Use `init --legacy` only when creating a separate non-Git project for an older installation.
- For a directory that already contains files but no Git repository, use your Git client to review and initialize it yourself. Studio creates Git repositories only in empty directories outside other checkouts. New workspaces must open at the checkout root. A nested legacy project with untracked history can still open in place.

Review both the repository and your shell settings before enabling credentials. Only open trusted local checkouts. Never accept a checkout with tracked evidence. Git commands can use local configuration. Do not use a shared account or open an untrusted copy of a Git directory.

## Map an existing repository

From the Studio source checkout, point the inspector at the root of a trusted local Git checkout. You can also copy the [fictional repair desk](https://github.com/TheFancyRobot/agent-studio/tree/main/examples/workspace) to a new directory for an offline exercise.

```sh
cp -R examples/workspace ../repair-desk
git -C ../repair-desk init
.venv/bin/ags workspace inspect ../repair-desk
.venv/bin/ags serve ../repair-desk
```

Expect one assistant at `services/phone/prompts/desk.md` and a Studio test at `testing/journeys/reminder.yaml`. Run the **repair** suite. The local demo confirms Thursday at 10. The mapped Vapi assistant is a file to inspect. This exercise makes no provider calls.

`workspace inspect` reads paths and content revisions without creating a registration or changing files. If the repository has no `studio.config.yml`, Studio proposes a mapping using recognized root layouts. Review `config`, `studio` and `resources`. Save only if the paths are correct. For example, in another checkout that has no configuration yet, replace `MAPPING_REVISION` with the exact `mapping_revision` you just reviewed.

```sh
.venv/bin/ags workspace inspect ../support
.venv/bin/ags workspace inspect ../support --save MAPPING_REVISION
git -C ../support diff --no-index /dev/null studio.config.yml
```

Git returns status 1 for a difference. Review the new file and commit it with your project. A concurrent change requires another inspection. Studio never replaces an existing configuration through `--save`. For custom layouts, create or edit the file yourself and inspect again. Keep provider credentials, runtime URLs and deployment permissions out of this mapping. Only use reviewed local projects.

### Choose resource paths

This version 1 file assigns separate names to two connections. Each provider root is relative to the checkout. Environment paths are relative to that provider root. Omitted resource types keep their defaults.

```yaml
version: 1
name: Support desk
providers:
  phone:
    type: vapi
    root: services/voice
    environments:
      dev:
        org: sandbox
        paths:
          assistants: prompts/**/*.md
          tools: functions/
          evals: [quality/evals/, regression/refunds.yml]
      prod: {org: production}
  chat:
    type: elevenlabs
    root: services/chat
    environments:
      dev:
        paths:
          agents: agent_configs/
studio:
  root: testing
  paths:
    scenarios: journeys/
    suites: suites/
    fixtures: shared/fixtures/
    rubrics: shared/checks/
    caller_profiles: personas/
```

Use a directory, file, glob or list. Directories include their subdirectories. Use a trailing slash for a directory that may be empty or absent. A `*` matches inside one component. A single `**/` matches zero or more directories. For `prompts/**/*.md`, the assistant at `prompts/team/hello.md` has logical ID `team/hello`. A file mapped individually uses its filename without the extension. Studio stops on an ambiguous ID, a file mapped twice, a missing required path or an unsafe link. Paths and provider IDs that differ only by case or Unicode normalization can collide on a different filesystem. Studio rejects those overlaps. Use non-hidden paths within the checkout. Nested Git repositories, hard links, symbolic links and private key files cannot be mapped.

| Provider | Defaults and overrides |
| --- | --- |
| `vapi` | [Vapi GitOps](https://github.com/VapiAI/gitops) uses `resources/<org>/` with `assistants`, `tools`, `squads`, `structuredOutputs` and `evals`. `simulationPersonalities`, `simulationScenarios`, `simulations` and `simulationSuites` map to `simulations/{personalities,scenarios,tests,suites}/`. The environment name supplies the org folder when `org` is absent. Leave `state/<org>/` and legacy state intact. |
| `elevenlabs` | [ElevenLabs GitOps](https://elevenlabs.io/docs/eleven-agents/customization/agents-as-code/gitops) uses `agents.json`, `tools.json` and `tests.json` plus `agent_configs/`, `tool_configs/` and `test_configs/`. Studio reads agent IDs and branch mappings. Map `agents`, `tools` or `tests` to override a directory. Keep `.elevenlabs/` private. |
| `retell` | Use Studio’s suggested `resources/<environment>/` with `agents`, `llms`, `conversationFlows`, `tools`, `tests` and `evals` or specify the paths in your existing repository. This convention borrows Vapi’s folder structure and keeps Retell data in its own format. |
| `livekit`, `pipecat`, `deepgram`, `openai-realtime`, `custom` | Keep the application’s own structure and map the declarative files you need. Studio recognizes a root `livekit.toml`. List other connections explicitly. |

With no `environments`, Studio uses `dev`. Detection looks at the checkout root. It skips unrelated files, links, nested checkouts and invalid organization names under `resources/`. Files inside a selected mapping still have to pass the path checks. For monorepos, set `root` explicitly for each connection. Use distinct files for each mapped environment. Studio lists JSON, Markdown, YAML, TOML and read-only TypeScript resources. It does not run code, start a provider sync or choose a target from the mapping. Provider tests and Studio scenarios stay separate. While the service is running, use `ags resources`, the MCP `resources` tool or `GET /api/resources` for the same inventory. No file contents or absolute paths appear in that list.

## Edit Studio definitions

New repositories start with `studio.config.yml`. The default Studio root is `studio/`. A directory appears as soon as its first file is saved. The [project schema](/agent-studio/reference/definitions/) still describes the combined YAML in the editor, API, CLI and MCP.

- Each `scenarios/` file contains one scenario object, including its `id`. A suite file contains a list of scenario IDs. A fixture contains caller turns, a rubric contains checks and a caller profile contains one profile object.
- A suite, fixture, rubric or caller profile takes its ID from its filename without `.yaml` or `.yml`. File `suites/repair.yaml` defines `repair`. A scenario keeps the ID inside its file. When you rename an ID, update references in the same edit. If the new scenario ID matches a single filename being released in that edit, Studio reuses the original path, even with a list or glob mapping. Changing only the case of a suite ID changes the filename and preserves unchanged YAML. Optional `project.yaml` preserves project name and scenario order when needed.
- Review **Preview → Line changes by file** before saving. Changes rewrite only affected files and can remove comments in those files. Edit comments and formatting on disk. Create new entries in an unambiguous directory mapping. With lists or globs, add a matching file on disk and reload.
- Studio checks project references and the source revision before saving. Changes to comments, paths or the configuration also change the split revision. The comment at the top of the combined YAML identifies the source files. Use the returned `revision` for automation. Changes to provider file contents have their own `mapping_revision`. A local resource revision cannot establish the deployed version.

If a save fails, preserve your draft, inspect `git status` and review the affected files before retrying. Each file is replaced atomically. Studio attempts rollback on a failed multi-file edit. An interrupted process can leave a partial change. Recover from a reviewed Git revision or protected backup, inspect the mapping and reopen. Avoid checking out branches or editing the same files during a save.

### Convert a single-file project

You can keep `studio.yaml` indefinitely. Use `studio: {file: studio.yaml}` in the mapping or create a new single-file Git project with `ags init --single-file`. To convert, stop writers and back up the original. Review the complete diff locally. It may contain private text.

```sh
.venv/bin/ags workspace split ../support
.venv/bin/ags workspace split ../support --apply REVISION
```

Replace `REVISION` with the conversion revision from the preview. Studio verifies the assembled definition and removes `studio.yaml` as shown in the diff. Review formatting and comment changes. Existing runs and pins remain in their original store. Publish the new project revision and renew any approvals tied to the old one. Before retrying a failed conversion, inspect the checkout as described above.

## Work side by side

Run `ags open` in a separate terminal for each checkout. With `STUDIO_PORT` unset, the OS picks a free loopback port. For example, if the printed port is 52140, use `STUDIO_PORT=52140 .venv/bin/ags project` in your CLI terminal. Use the same port for that checkout's MCP process or REST client. The port can change on restart. For a fixed port, use `STUDIO_PORT=8766 .venv/bin/ags serve ../customer-service`. The existing `serve` default is 8765.

Two services cannot open the same evidence at once. Each service has separate stored accounts, settings and runs. Shell environment overrides apply to every child that inherits them. Start each service from the intended account environment. Switching Git branches keeps the private history. A second clone or linked worktree has a separate history. Save drafts before changing branches.

## Find and protect your evidence

Run `.venv/bin/ags workspace list` locally. Keep its output private. Each registration has an `id`, a checkout `path` and a `private` directory. New evidence lives inside that private directory in `.agent-studio/`. The default parent is `~/.local/share/agent-studio/workspaces`. An absolute `XDG_DATA_HOME` replaces `~/.local/share`. Use the same data home for every operation, including team workers. Keep it outside Git. Changing the data home selects a different registry.

Legacy histories still live in the workspace's own `.agent-studio/`. An untracked legacy history takes precedence on a previously unregistered checkout. If both histories exist, Studio stops. Preserve both copies before deciding which to restore.

For [backup, passphrase changes and key rotation](/agent-studio/guides/encryption/), give Studio the checkout path. Choose an external key and backup location outside both directories. Stop all writers before copying the complete private directory and the matching checkout to protected storage. Keep a separate copy of the recovery key.

## Move or restore a checkout

1. Stop the server and any team workers. Note the ID and both paths from `ags workspace list`. Back up the checkout and private directory.
2. Move the checkout or restore its trusted replacement. Preserve the registration and history in the data home. When restoring on another machine, restore the complete private directory with its original ID under that machine's private registry. Keep the directory accessible only to your account.
3. Verify the new location and its contents. Run `.venv/bin/ags workspace relink WORKSPACE_ID ../moved-checkout` with the ID from step 1. This deliberately gives the replacement checkout access to the original history and saved accounts. It does not move files.
4. Open the new checkout and check a known run and pin. If the original key is unavailable, use the matching [recovery key](/agent-studio/guides/encryption/#back-up-and-recover).

A missing or replaced checkout, missing history or interrupted migration needs investigation. Do not create a new history over a backup. Stop all writers and [check the recovery guidance](/agent-studio/guides/encryption/#if-something-goes-wrong) first.
