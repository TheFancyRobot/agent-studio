---
title: Upgrade a local workspace
description: Rehearse an upgrade on a separate copy and keep a way back to your previous build.
sidebar:
  order: 20
---

Keep the old application and its workspace together until you have verified the replacement. These instructions cover a single-user local workspace. Team administrators need a separate PostgreSQL backup and migration plan. Stop team workers and dispatch timers before taking any copy.

## Before you start

If you used an earlier [provider delivery preview](/agent-studio/guides/provider-delivery/#deploy-and-reconcile), reconcile all pending changes in that build before upgrading. Keep the original policy, mapping, branch and commit available. The new build may be unable to identify the original destination from an older pending record. Never resend a request solely because you changed versions.

1. Record the installed build or Git commit, enabled plugins and required provider settings. Keep the old installation available. Install the new build in a separate environment. See the [quickstart](/agent-studio/guides/quickstart/) for build steps.
2. Wait for active runs, grading and publications to finish. Record a known run ID, a pinned baseline, an expected evaluation result and, if relevant, a recording you can play. If you use case plans, [record the original evidence](#check-an-existing-case-plan) while the old server is running. Then stop the server and any other writer.
3. Back up the entire workspace on protected storage, including hidden files and all Studio definitions. Include the complete `.agent-studio` directory wherever it resides. For a [registered checkout](/agent-studio/guides/workspaces/#find-and-protect-your-evidence), also copy the entire private directory listed by `ags workspace list`. Preserve file permissions. A Git clone alone omits local evidence. For an encrypted workspace, [back up the recovery key](/agent-studio/guides/encryption/#back-up-and-recover) separately with the old build.
4. Make a second, writable copy for the upgrade. Keep the original backup offline. Verify the application upgrade before changing how the workspace unlocks. Preserve the original key header for rollback, especially if the previous build predates passphrase support.

## Check the new build

Use the new environment and the **writable copy**. For a registered checkout, use a separate `XDG_DATA_HOME` and [relink the copied registration](/agent-studio/guides/workspaces/#move-or-restore-a-checkout) inside that data home. Never relink the live registration for a rehearsal. Keep automated clients, schedulers and outbound integrations disconnected. A restored workspace can include saved credentials, queued approvals and earlier retry keys. Never start a new call to determine whether an old one completed.

Block outbound access from the copy **before opening the browser**. If a saved account has no catalog or the catalog belongs to a different account revision, opening Studio can trigger provider discovery.

```sh
export STUDIO_KEY_FILE="$HOME/.studio-keys/booking-recovery.key"
export STUDIO_PORT=18767
.venv/bin/agent-studio serve ../booking-upgrade
```

For a plaintext workspace, omit the key setting. For a passphrase workspace, you can unset `STUDIO_KEY_FILE` and unlock in the terminal if the new build supports startup passphrases. Open `http://127.0.0.1:18767` in a new browser profile. Check the project name, run history, baseline pin, grading versions and any saved recording. In a second terminal, use the same port and check the project's encryption status. Expect `True` for an encrypted workspace. Keep the output private.

```sh
export STUDIO_PORT=18767
.venv/bin/agent-studio project | .venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["encrypted"])'
.venv/bin/agent-studio show KNOWN_RUN_ID
.venv/bin/agent-studio verification KNOWN_RUN_ID
```

Use a run with launch tracking for the `verification` command. Compare its gate with the recorded decision. If the workspace has a call recording, open its original attempt, play it and seek within the audio. Repeat this check on the restored backup before using it. Stop and restart the new server and check again. Before reconnecting clients, verify the target configuration, plugin versions and any pending work with the operator. Designate one copy as the active workspace so old and new installations cannot both process the same work.

### Check an existing case plan

Before the backup, run the applicable checks below against the old server. Replace the uppercase arguments. Keep the following evidence on protected storage because case inputs can be private.

- Record the [plan request key](/agent-studio/guides/automation/#case-datasets-and-launch-plans), launches, run IDs, dataset name and revision, case IDs, saved values and expected outcomes.
- For a plan with two launches, record the comparison rows and which run ID from each launch you compared.
- For a reviewed change, record its reference, the human review and the automated decision for the run you checked.

```sh
.venv/bin/agent-studio launch_plan_status REQUEST_KEY
.venv/bin/agent-studio dataset DATASET_NAME --revision SAVED_REVISION
# Only for a plan with two launches
.venv/bin/agent-studio regressions LATER_RUN_ID --baseline EARLIER_RUN_ID
```

If the change was reviewed, read the human review with `.venv/bin/agent-studio change_review CHANGE_REFERENCE`. Check the automated decision separately with `.venv/bin/agent-studio verification RUN_ID` using a run from that change.

Repeat the same reads on the isolated upgrade and again after restart. Compare each result with the original evidence. A newer dataset revision can coexist with the one used in the plan.

These commands only read evidence. If a receipt is missing or the IDs differ, stop and check the backup date and workspace path before reconnecting any clients. A new plan can repeat paid calls.

### Check voice accounts after an upgrade

In **Settings → Integrations**, compare **Provider accounts** with your pre-upgrade list. A saved catalog can show agents even when this installation cannot run them. In **Test setup**, check the profile, mode and agent name together. Selecting a target does not start a call. Check each [Vapi profile](/agent-studio/guides/accounts/#replace-or-remove) separately, especially when agents have similar names.

If you see **Server connection active · Saved copy inactive**, check the [server override](/agent-studio/guides/accounts/#troubleshooting). Studio hides **Manage** for that saved copy.

If a [Retell voice](/agent-studio/guides/retell/#enable-voice-calls) target is missing from an active saved account, open **Manage** and see whether **Enable voice calls** is selected. The private key field stays blank. Choose **Cancel** without entering the key again. Check that the installation has both the `voice` and `retell` extras and that caller synthesis and reply transcription are ready. Restart the test copy after restoring missing packages and check the same profile again.

Leave **Refresh targets** alone during an offline rehearsal. If discovery failed, keep the account saved. After verifying the installation and reconnecting the active workspace, choose **Refresh targets** in **Test setup**. This checks saved accounts except those overridden by the server environment. Compare the [target list](/agent-studio/guides/accounts/) again before starting a test.

## Roll back from the backup

If a key fails, evidence is missing or the server stops during startup, stop the new build. Preserve the candidate copy for diagnosis. Restore the untouched backup into a **fresh directory** and open it with the old application and its matching key. Repeat the checks above. Do not point an old application at history written by a newer build.

Older builds that support only Retell chat cannot load accounts saved with [Retell voice](/agent-studio/guides/retell/) enabled. Keep the backup taken before enabling that option.

Rollback restores the snapshot time. New results, revocations and retry records created afterward can be absent. Review those differences before restoring access or resuming automation. A restored backup cannot reverse a provider call, a tool action or an external publication.

## Rehearse with fictional data

Contributors can run this check from the new source checkout with Python 3.11–3.14. Supply two trusted virtual environments containing separately installed Agent Studio wheels. The check rejects editable installs and packages imported from outside their own environment. Both builds must support encrypted workspaces, launch gates, retry keys and the bundled booking demo. Paths below are examples.

```sh
python3 scripts/check_upgrade.py ../old-env/bin/python ../new-env/bin/python
```

Expect `original passed`, `candidate passed` and `rollback passed`. The script creates its own temporary directory and uses private key files so it can exercise builds that predate startup passphrases. It compares the saved runs, definition revision and pins, checks a retry, adds a passing launch, reopens the upgraded copy and restores the original snapshot with the previous build. A failure exits nonzero. It never opens your workspace. This exercise does not cover recordings, third-party providers or PostgreSQL.

## Rehearse a Git workspace upgrade

Run this check from the candidate source checkout with Git and an installed candidate wheel, using the Python executable in that wheel’s virtual environment. Use a trusted previous installation that supports `ags open`, `ags workspace relink` and the lightweight Vapi starter. Use a local temporary directory outside Git with room for three checkout copies and private history. The machine needs free loopback ports. No provider keys or Git hosting account are needed.

```sh
../new-env/bin/python -I scripts/check_workspaces.py --previous ../old-env/bin/ags
```

The check creates a fictional booking project and a recovery key. The previous version saves an encrypted run and a baseline pin. The candidate opens a copy with its own private registry, a clone and a linked worktree. It compares REST, CLI and MCP revisions, commits one assistant on a topic branch, hands it off to a temporary local Git remote and pulls that commit in the clone. It switches branches and restarts before restoring a separate copy of the original backup with the previous version. Both restores must have the original Git branch and commit, a clean checkout and no assistant from the candidate.

Expect three success messages ending with `Restart and rollback from the untouched snapshot passed`. A failure exits nonzero. Check the installation paths, Git version and permission to bind a loopback port before rerunning. The check removes its temporary files on exit. It never uses a saved checkout or deploys an agent.

Omit `--previous` to exercise backup, restart and recovery with one installed wheel, as in application CI. Use the two-installation command for upgrade evidence. Run the [provider tests](/agent-studio/guides/provider-delivery/#verification-limits) separately. The local remote has no hosted workflows or branch protections. Live account checks still need dedicated test destinations and approval.
