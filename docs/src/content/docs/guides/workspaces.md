---
title: Work with Git repositories
description: Start from a provider layout, map and edit files in an existing checkout, switch workspaces and reconnect private history.
sidebar:
  order: 1
---

A Git workspace pairs a local checkout with private storage on this machine. Commit your test definitions. Keep credentials, run history and recordings in the private store. Reviewing and sharing the repository does not share your evidence.

If Studio is already running, [add a repository](#add-a-repository-in-the-browser) or [open and switch workspaces](#open-and-switch-workspaces) from the folder menu. You can set up encryption there without opening a terminal.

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

## Add a repository in the browser

Select the folder menu in the header. It shows the checkout name or **Local workspace**. Choose **Add workspace**. Only add repositories you trust.

- **Local repository** uses an existing Git checkout in place. Enter its root on the Studio machine, for example `~/dev/customer-service`, and choose **Add workspace**. For a monorepo, select the Git root and map provider subdirectories there.
- **Remote repository** clones the default branch. Use a full HTTPS or SSH URL such as `https://github.com/your-team/customer-service.git` or `git@github.com:your-team/customer-service.git`. Keep tokens and passwords out of the URL. Check the destination and choose **Clone and add**. Studio creates the parent directory if needed. An existing destination, even an empty one, stops the clone.

Studio registers projects that already have `studio.config.yml` or `studio.yaml`. Otherwise, review the proposed `studio.config.yml` before choosing **Save mapping and add**. Cancel to leave the files unchanged. A completed clone stays on disk even if you cancel or validation fails. Fix any definition errors and retry with **Local repository**.

The new entry appears as **Stopped**. Choose [Open](#open-and-switch-workspaces) to use it. Registration never copies credentials or runs tests.

### Choose the clone directory

In **Remote repository**, edit **Clone directory** and choose **Save directory**. This preference applies to future clones across the same Studio data home. Existing copies stay where they are. The default is `~/.local/share/agent-studio/checkouts`. Choose a directory outside other Git repositories and private history.

To override the browser setting, create `~/.local/share/agent-studio/settings.yaml` as your own regular file. An absolute `XDG_DATA_HOME` replaces `~/.local/share` in both paths. Use an absolute path or start it with `~/`.

```yaml
clone_directory: ~/dev/studio-projects
```

**YAML always wins.** Studio reads this machine file again on every save and clone. The field becomes read-only under **Managed by YAML**. If the setting changes while the form is open, reopen the form to confirm the new path. An invalid file blocks cloning. Correct the file or remove it to restore the saved browser preference or default. A repository's own configuration cannot change this setting.

For private repositories, use an HTTPS credential helper or noninteractive SSH access on the Studio machine. The browser clone uses Git’s system and user credential settings, including ordered helpers, resets, username and `useHttpPath`. A helper configured only inside another checkout does not apply. Studio ignores Git URL rewrites and disables submodules, hooks and templates for web clones.

For repositories that require an interactive sign-in, custom filters, special encodings or a different default branch, clone in your Git client first and use **Local repository**.

## Open and switch workspaces

1. In the header, choose **Local workspace** or the current checkout name. Find a registered checkout by name or ID and choose **Open**.
2. On first open, enter a unique passphrase of at least 12 characters twice. Keep a copy in a password manager. Choose **Encrypt and open**. Cancelling before submission leaves the checkout registered with no new history.
3. For an existing [passphrase workspace](/agent-studio/guides/encryption/#choose-where-to-keep-the-key), choose **Unlock and open** after entering the original passphrase. If the system keychain already unlocks this workspace, Studio opens it directly. A failed unlock leaves the history in place.
4. Check the name in the header. Use **Switch** to move to a running workspace in this tab, or **Open tab** to [work side by side](#work-side-by-side). From a checkout opened here, you can also switch back to the original workspace.

**Switching and closing a tab leave services running and unlocked.** To stop a workspace opened from the browser, switch to it, open the folder menu and choose **Close workspace → Close and return**. Save edits in other tabs first. Finish active runs and wait for writes to complete. All tabs for this workspace disconnect. The current tab returns to the original workspace and other workspaces keep running.

Keep the original Studio service running. Stopping it also stops the workspaces it opened. After restarting, use **Open** again. Use **Refresh list** if the state changes in another tab. If a saved path no longer matches, [verify the move](#move-or-restore-a-checkout) before retrying. Preserve the original history and [check recovery options](/agent-studio/guides/encryption/#if-something-goes-wrong) if unlocking still fails.

## Clone a trusted repository

Use a new directory with an existing parent outside any checkout. Replace the example URL and branch with your own, or omit `--branch` for the default branch.

```sh
.venv/bin/ags workspace clone https://github.com/your-account/your-agents.git ../support --branch review/desk
.venv/bin/ags workspace inspect ../support
```

Clone creates an owner-only checkout directory, names the remote `origin` and prints the checkout path and branch. It does not open a service, copy private history, initialize submodules or install dependencies. Review the mapping and save it if needed. An empty provider template can have no organizations to discover. Add the [configuration](#map-an-existing-repository) for the account you intend to use.

Use an absolute local path, HTTPS or SSH. Studio supports both `git@host:owner/repo.git` and `ssh://build-bot@example.org:2222/team/repo.git`. Configure a Git credential helper or SSH agent first. Studio uses your installed Git and disables terminal prompts and HTTP redirects, including URL-specific redirect settings. Studio skips extra bundle downloads advertised by a server or configured through `fetch.bundleURI`. Your Git settings stay unchanged. Use the full clone URL. Studio checks the temporary checkout’s Git configuration with the same initial branch Git will use for the clone. It refuses URL rewrites and competing origin URLs, including those from conditional configuration files. Studio disables hooks while checking out the incoming files. Use your Git client if you have configured hooks for these operations. Never include a password, access token, query string or fragment in a remote URL. Inspect filters in your Git client before cloning a repository that requires them.

## Choose a provider starter

Use a new directory outside Git. These examples create independent checkouts. Choose one, then open it with `ags open`.

```sh
.venv/bin/ags init ../reception --provider vapi --org sandbox
.venv/bin/ags init ../appointments --provider elevenlabs
.venv/bin/ags init ../orders --provider retell
```

- **Vapi** starts offline with folders under `resources/sandbox/` and `state/sandbox/`. The default organization is `dev`. The mapping binds this folder to the `dev` environment. No account is connected. Use `--org` with lowercase letters, digits and interior hyphens.
- **ElevenLabs** starts offline with the three registries, config directories and placeholder environment file from the [CLI 1.21.0 initialization layout](https://github.com/elevenlabs/cli/blob/ccbc3ddf0b2face5d736d78b61de143a57a9c15a/cli/elevenlabs/workflow/agents.rs). Add `--template lightweight` to create directories only. Saving a new resource creates its registry if needed.
- **Retell** uses a lightweight Studio layout inspired by Vapi. Keep agents, LLMs, conversation flows, tools, tests and evals in separate folders under `resources/dev/`. Use your existing editor for native JSON. No official Retell GitOps starter was identified.
- **Application projects** such as LiveKit and Pipecat keep their native code, dependencies and test runners. Start with the provider’s own application project and [map the checkout](#map-an-existing-repository). Use the same mapping approach for Deepgram, OpenAI Realtime and custom providers.

To include the entire [Vapi GitOps starter](https://github.com/VapiAI/gitops/tree/8f2dbb7b5d74b9a1891eea3ed0c9fe8670f035eb), allow HTTPS access to GitHub and choose the full template.

```sh
.venv/bin/ags init ../phone --provider vapi --template full --org sandbox
git -C ../phone status --short
.venv/bin/ags open ../phone
```

Expect the upstream license, documentation, examples, workflows and CLI source beside `studio.config.yml`. Studio fetches the pinned tree without attaching the upstream history or remote. It runs no setup scripts. The organization directory stays absent until you import or create resources, so upstream setup can initialize it first. Review scripts and workflows before installing dependencies or pushing to a host that runs CI. Keep credentials, local baselines and snapshots out of Git. Shared Vapi organization and state files follow the [upstream state guide](https://github.com/VapiAI/gitops/blob/8f2dbb7b5d74b9a1891eea3ed0c9fe8670f035eb/state/README.md).

If the download fails, retry or use the offline starter. If initialization stops after creating a checkout, inspect the files and registration before retrying. Preserve any local changes. Use a fresh directory for another starter. Git omits empty directories in a clone, so the mapping also works before the first resource is saved.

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

With no `environments`, Studio uses `dev`. Detection looks at the checkout root. It skips unrelated files, links, nested checkouts and invalid organization names under `resources/`. Files inside a selected mapping still have to pass the path checks. For monorepos, set `root` explicitly for each connection. Use distinct files for each mapped environment. Even if your paths filter out an ElevenLabs registry entry, keep its file separate from Studio definitions and other providers. Using another spelling of the same filename, including reordered combining marks, does not make the file available to a second provider. Changes to a registry invalidate a pending edit. Studio lists JSON, Markdown, YAML, TOML and read-only TypeScript resources. It does not run code, start a provider sync or choose a target from the mapping. Provider tests and Studio scenarios stay separate. While the service is running, use `ags resources`, the MCP `resources` tool or `GET /api/resources` for the same inventory. No file contents or absolute paths appear in that list.

## Edit provider files

Open the checkout menu in the header and select **Resources**. Search by path, provider alias, environment or type. A saved `studio.config.yml` is required. Stop the service before saving a new mapping with `workspace inspect`. Select a file to view the source. Use **New resource** for a single directory mapping. For a glob, list or individual path, add the file with your editor and refresh the inventory.

Try the offline Vapi starter above. Choose **vapi · dev · assistants**, enter `desk` and select `.md`. Paste this example into **File contents**.

```markdown
---
name: Repair desk
model:
  provider: openai
  model: gpt-4.1
---

Help callers check a fictional repair appointment.
```

Choose **Preview changes**. Expect `resources/sandbox/assistants/desk.md` with no changes to provider state. Choose **Save changes**, then review the file in Git. The editor accepts Vapi YAML and Markdown assistants, Vapi YAML resources and ElevenLabs JSON, YAML and TOML. TypeScript and other mapped files open as read-only text. Studio skips Vapi Markdown and YAML backups ending in `.bkp` or `.dashboard` before the extension. It shows locally mapped files even when a provider ignore rule would exclude them from deployment. A save never runs a script, places a call, commits or deploys.

Preview checks syntax and shows direct Vapi references missing from this connection and environment. A warning lets you add a related resource later. Studio does not expand includes, run the upstream validators or check the live service. Use the provider’s own validation before deploying. New ElevenLabs files also show the proposed registry entry. Adding a resource appends one entry and leaves the rest of the registry intact, including existing branch and agent IDs. For a new tool, specify `type: client` or `type: webhook`. If only the registry declares a tool or test type, the configuration can keep omitting it. Changing a registered type or removing it from a file that specifies it requires reviewing the registry and configuration together outside Studio. Tool and test changes can affect multiple agents.

While Studio prepares the preview, the fields are locked. Choose **Back to editor** to revise the draft. If browser Back would reopen a run list and discard your changes, cancel the prompt to keep editing.

Review every changed path, including new registry entries. If the checkout changes during review, return to the editor, copy your draft somewhere private and reopen the file after refreshing. Compare it with the latest version before submitting again. After an interruption, review the resource and its registry together before retrying.

## Review Git changes

Open the checkout menu and choose **Git**. The header shows your local branch and commit. A new branch can have no commits yet. A detached checkout shows the current commit without a branch. Ahead and behind counts compare with the last fetched upstream. Studio uses the local Git snapshot and disables lazy fetching.

Git can run configured filters during status checks. For tracked files, Git compares a temporary snapshot of the validated file and its applicable `.gitattributes` rules with the actual index. This respects line-ending rules without adding the working copy to the repository's object database. The diff displays carriage returns as `␍`. Review unstaged edits that use a custom filter driver in your Git client. Drivers can depend on other checkout files outside the snapshot.

After saving the repair desk example, filter by `desk.md` and open the file. **Unstaged** compares your working copy with the index. **Staged** compares the index with the current commit. If you edit a staged file again, review both versions. Renames appear as a deletion and an addition. Open a file to read its latest contents. A diff stays fixed while open. Use **Refresh list** after changing files in another application. Conflicts require resolution in your Git client.

Studio shows ordinary UTF-8 files up to 1 MB and 4,000 lines across the two versions. The root `.gitignore` has a 256,000 character limit. Check binary files, links, submodules, unusually named files and hidden paths other than the root `.gitignore` in your Git client. A count of excluded changes means the checkout still has changes. Keep secrets outside the checkout. Git can show untracked files that are not ignored. The Git view can read files outside the resource mapping, including unrelated edits in a monorepo.

## Commit selected files

Configure a Git author name and email on your workstation first. In **Workspaces → Git**, open a change and select **Stage file**. Studio stages the reviewed file using Git’s line-ending rules and executable-bit setting. Check **Staged** to see the text Git will commit. If replacing a file with a directory or the reverse, stage the deletions first and include them with the new paths in the same commit. If some lines are already staged, compare both versions before replacing the staged copy. **Unstage file** restores the index entry from the current commit and leaves your working copy in place. If the file has both staged and unstaged changes, Studio asks before either action because you could lose edits saved only in the index. Cancel to keep both versions.

1. Stage `studio.config.yml`, `.gitignore` and the files for the example you want to keep. Use **Commit files** and check up to 100 paths to include. At the limit, uncheck one file before selecting another. A filter on the Git list does not select files.
2. Enter a commit message and select **Review commit**. Compare the staged text with the previous commit, then choose **Create commit**. Later edits and other staged files stay in place. This records a local commit. It does not push or deploy anything.
3. Check the new commit ID and remaining changes. If another client changes the index, refresh and review again. If Git reports an error, inspect `git status` and `git log -1` before retrying. Studio honors Git’s commit signing setting and updates the selected branch only if its previous commit still matches. Repositories using executable commit hooks require your Git client.

## Work on a branch

After the first commit, choose **Branches**. Enter a new local branch name such as `review/desk` and choose **Create branch**. It starts at the current commit and carries your local edits. To switch to an existing branch, finish active runs, commit or move pending changes yourself and select the branch. Check its commit before switching. Studio locks that branch while switching. Use your Git client if a checkout hook is executable or registered in Git configuration, even if the registered command is disabled. Studio disables hooks during the switch so a hook added by the incoming branch cannot run. If the branch moves before Studio locks it, refresh the list and review the new commit. For repositories using reftable storage, switch existing branches in your Git client. Use a full checkout with consistent capitalization and Unicode spelling for Studio paths. The target must contain a usable Studio definition without tracked private history. Move ignored files and directories out of the target Studio paths, including differently capitalized copies. If Studio reports a switched branch with an invalid project, inspect the checkout and switch back with your Git client before editing. Use your Git client for filtered files, custom encodings, sparse checkouts or files marked assume-unchanged. Studio does not force a switch, overwrite an ignored file or automatically stash changes.

The checkout keeps its private history and credentials across branch changes. A linked worktree has its own registration. Resolve an unfinished merge, a branch held by another worktree or an incompatible project in your Git client. If Git changes during the switch, inspect `git status` and `git log -1` before editing. Refresh Studio afterward.

## Fetch, pull or push a branch

Studio queues other Git changes, project saves and run starts until the transfer finishes. You can still read run history.

Review the destination in the terminal. Choose one trusted non-mirror remote with the same single fetch and push URL. Avoid chained URL rewrites. For each push, Studio checks the effective URLs and hooks again with the temporary remote name it will use for the transfer. This keeps Git from updating unrelated local branches through custom tracking rules. The temporary name is never saved in your Git configuration. Enabling transfers authorizes any client of this loopback service to use your Git credentials with that remote. Omit `--git-remote` to keep remote transfers off.

```sh
git -C ../support remote -v
.venv/bin/ags open ../support --git-remote origin
```

1. In **Workspaces → Git**, [create or select a topic branch](#work-on-a-branch) with a commit. Choose **Remote**, check the URL and select **Fetch branch**. This reads the same branch name on that remote and updates its tracking ref if present. If the tracking ref points at another ref, repair it in your Git client before fetching. It leaves working files in place.
2. Compare the two commit IDs, ahead and behind counts and affected paths. Review the commit history and contents with your Git client. A new remote branch includes the entire reachable history. Check that no commit contains secrets, including files deleted later.
3. If behind, finish active runs and commit or move all pending changes. **Pull branch** advances a clean checkout to the reviewed commit. If ahead, **Push branch** sends the commits. **Publish branch** creates a missing branch. Staged files, later edits and local tags stay local. A push can run workflows or trigger a deployment on the host. Check required pull requests and protections first.
4. Fetch again to verify the two commits match. If a fetch fails, retry **Fetch branch** in the same dialog. Studio checks the current branch and destination again. If the branch or destination changed, refresh and review again. Reopen Studio after changing the remote configuration.

Studio compares again at confirmation and accepts only fast-forward updates or a new branch. A pull locks the current branch and `HEAD` and checks that the branch and commit still match your review before updating files. Git checks for ignored files and directories while updating the checkout. If any block the pull, move them to safety before retrying. Finish any pending squash in your Git client first. Use that client for pulls in reftable repositories, where Git cannot lock the branch and update its recovery reference separately. A push uses a Git lease against the exact reviewed remote commit after verifying ancestry. If the histories diverge, reconcile them with your Git client. Studio never automatically stashes or resolves a conflict.

Use a complete checkout. For shallow or rewritten history, Git hooks, branch-specific merge options, unusual paths, more than 500 affected paths, private files or complex remotes, use your Git client. Path checks cannot detect secrets inside arbitrary files. If credentials fail or a transfer times out, inspect the remote branch and `git status` before retrying. A push can succeed even if its reply is lost. If a pull is interrupted, check `git diff`, `git diff --cached` and `git log -1` before retrying. The checkout and branch can finish updating at different times.

## Edit Studio definitions

New repositories start with `studio.config.yml`. The default Studio root is `studio/`. A directory appears as soon as its first file is saved. The [project schema](/agent-studio/reference/definitions/) still describes the combined YAML in the editor, API, CLI and MCP.

- Each `scenarios/` file contains one scenario object, including its `id`. A suite file contains a list of scenario IDs. A fixture contains caller turns, a rubric contains checks and a caller profile contains one profile object.
- A suite, fixture, rubric or caller profile takes its ID from its filename without `.yaml` or `.yml`. File `suites/repair.yaml` defines `repair`. A scenario keeps the ID inside its file. When you rename an ID, update references in the same edit. If the new scenario ID matches a single filename being released in that edit, Studio reuses the original path, even with a list or glob mapping. Changing only the case of a suite ID changes the filename and preserves unchanged YAML. Optional `project.yaml` preserves project name and scenario order when needed.
- Review **Preview → Line changes by file** before saving. Changes rewrite only affected files and can remove comments in those files. Edit comments and formatting on disk. Create new entries in an unambiguous directory mapping. With lists or globs, add a matching file on disk and reload.
- Studio checks project references and the source revision before saving. Changes to comments, paths or the configuration also change the split revision. The comment at the top of the combined YAML identifies the source files. Use the returned `revision` for automation. Changes to provider file contents have their own `mapping_revision`. Use the current service’s `edit_revision` for [provider file requests](/agent-studio/guides/automation/). It changes when the service restarts or the resource inventory changes. A local resource revision cannot establish the deployed version.

If a save fails, preserve your draft, inspect `git status` and review the affected files before retrying. Each file is replaced atomically. Studio attempts rollback on a failed multi-file edit. An interrupted process can leave a partial change. Recover from a reviewed Git revision or protected backup, inspect the mapping and reopen. Avoid checking out branches or editing the same files during a save.

### Convert a single-file project

You can keep `studio.yaml` indefinitely. Use `studio: {file: studio.yaml}` in the mapping or create a new single-file Git project with `ags init --single-file`. To convert, stop writers and back up the original. Review the complete diff locally. It may contain private text.

```sh
.venv/bin/ags workspace split ../support
.venv/bin/ags workspace split ../support --apply REVISION
```

Replace `REVISION` with the conversion revision from the preview. Studio verifies the assembled definition and removes `studio.yaml` as shown in the diff. Review formatting and comment changes. Existing runs and pins remain in their original store. Publish the new project revision and renew any approvals tied to the old one. Before retrying a failed conversion, inspect the checkout as described above.

## Work side by side

Each running checkout uses a separate loopback port. Choose **Open tab** in the folder menu to keep both tabs available. Use the port in that tab's address for CLI, MCP or REST. For example, if the port is 52140, use `STUDIO_PORT=52140 .venv/bin/ags project`. The port can change on restart.

Two services cannot open the same evidence at once. Each service has separate stored accounts, settings and runs. Switching Git branches keeps the private history. A second clone or linked worktree has a separate history. Save drafts before changing branches.

Browser launches leave the original service's provider overrides, plugins, private key file and Git remote authorization behind. For a checkout that requires those launch options, run `ags open --id ID` with its own environment and refresh the list. Reopen older in-place histories by path. If a separately started service doesn't list your original workspace, use browser **Back** to return. Stop separately launched services where you started them. For a fixed port, use `STUDIO_PORT=8766 .venv/bin/ags serve ../customer-service`. The default for `serve` is 8765.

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
