---
title: Run a test on a team worker
description: Queue a published scenario or suite, approve one job on an encrypted worker and recover a result after a disconnect.
---

This optional loopback preview lets a team member or a service queue a published test and see each scenario’s execution status and evaluation verdict. A worker operator reviews the selection, approves a specific job and chooses a configured target. **Queueing alone never contacts the target.** Use the fictional `demo-fixed` target for this exercise. No model, phone call or provider account is required.

## Try the automated exercise

Run the [passkey lab](/agent-studio/reference/passkeys/#try-it-without-a-personal-passkey) in a checkout with Docker. The tests include a CLI submission, a retry through MCP, a worker running the two booking scenarios and a browser reading the outcomes. The lab also tests a lost response, cancellation and a revoked key. A loopback chat fixture accepts the worker’s first request and disconnects before replying. Recovery after a simulated lost result write keeps the same outcome and sends no second request. The submitting service and a signed-in team member can both inspect the shared outcome. Run `.venv/bin/python -m pytest -q tests/test_team_jobs.py` to check recovery before dispatch and rejection of results for the wrong scope.

A separate rehearsal created a virtual passkey and encrypted catalog with the #57 catalog-only build on a disposable PostgreSQL 19 cluster. Applying migration 006 and starting the #60 build preserved the catalog, the existing browser session, sign-in and service access restrictions. The same user then queued a fictional booking suite that the scoped worker completed. This verifies the tested migration path with fictional data.

## Rehearse restoring a team backup

Before adding migration 006, stop the team server, workers and dispatch timers. Save a database backup and keep the organization keys separately. Preserve the database role setup. A [single-database dump](https://www.postgresql.org/docs/current/app-pgdump.html) omits cluster roles.

Restore into a new database with matching role names. [Reconcile later access changes](#reconcile-access-before-reconnecting) before starting the old build in isolation with the matching organization key. Check an existing sign-in, a known catalog version and both an allowed and a denied request before reconnecting workers. In a disposable PostgreSQL 19 rehearsal, restoring a pre-006 backup into a fresh cluster preserved those checks. The snapshot did not contain jobs submitted after backup.

Keep the original worker workspace if you reapply the migration and need to recover job evidence. In the rehearsal, explicitly resubmitting the same job ID, scope and catalog revision to that worker reused both saved run IDs without invoking the target again. A restored database or a new worker workspace cannot establish whether a post-backup provider call ran.

For a queue already on 006, record the counts and IDs of queued and completed jobs before upgrading. Restore the backup into a separate test database with matching roles. Apply 007 and the selected optional migrations there first. Check that a queued job stays queued, a finished result decrypts, and retrying both submissions preserves the IDs. Confirm an unauthorized environment still denies access. Recheck your sharing and cleanup policy before enabling workers. A backup can contain summaries that have since expired or been deleted.

In a PostgreSQL 19.0 exercise with fictional data, applying 007 through 010 preserved one queued job, one encrypted result, an existing test session and two saved worker runs. Both the 006 and 010 dumps restored into fresh databases. Restoring 006 and reapplying the migrations preserved the same data. An environment limit of zero hid the saved result on the upgraded schema.

For an installation with [shared reviews](#review-a-shared-result), check one previously reviewed result after restoration. Compare its job ID, version, original outcomes and review revision. Check a queued job too. A fresh copy of migration 012 leaves reviews disabled in every environment. Restoring a database that already had 012 also restores its sharing settings. Review those settings before opening access.

In a separate PostgreSQL 19.0 rehearsal, the 010 backup restored without a human decision. The 012 backup restored the saved decision next to the same original results. The earlier server code could still read the results with 012 installed. Clearing the stored summary removed the decision.

In the same lab, a migration 012 backup with a decision restored without trace sharing. Applying 013 left it off. After an operator [shared a trace](#share-a-redacted-trace), restoring the 013 backup preserved the trace, decision, original summary and queued job. The previous server could read the summary and decision on the new schema. Check sharing settings after a restore. Clearing the summary removes both attachments.

For [reviewer assignment](#assign-a-reviewer), the 013 backup restored without assignments. Applying 014 left them off. Restoring the enabled 014 database kept the assignment, decision, trace, worker results and queued job. The earlier server could still show the decision and trace. Confirm the intended reviewer’s access before reopening the queue.

### Reconcile access before reconnecting

A backup can restore access withdrawn after the snapshot. Compare the restore with a trusted record kept separately from the backup. Include sign-outs, replaced sessions and invitations that were replaced or used. Keep codes and cookies out of that record. If you cannot confirm which sessions or invitations changed or who should have access, keep clients, workers and timers disconnected.

While isolated, reapply later suspensions, [passkey resets](/agent-studio/reference/passkeys/#recover-a-lost-or-exposed-passkey), key revocations, grant changes and sharing restrictions. End restored sessions that were signed out or replaced. Cancel any restored invitation that has since been replaced or used.

[Sign-in history](/agent-studio/reference/passkeys/#inspect-sign-in-history) identifies the account. To clear **all** restored sessions and pending invitations for an affected user, [disable that user](/agent-studio/reference/team-access/#try-a-grant) on the isolated copy. This preserves existing passkeys. Re-enable the user only after confirming their current access and passkeys. Have them sign in again. Issue a fresh invitation only if needed.

Try this with the disposable [reviewer assignment](#assign-a-reviewer) and [shared trace](#share-a-redacted-trace) examples. Use a fictional service with a [test key](/agent-studio/reference/team-access/#rotate-a-service-key-with-the-cli) that can read the sandbox catalog and passes the sandbox `run.start` check.

1. With Alice signed in, stop the team server and workers. Take a backup. Then [disable Alice](/agent-studio/reference/team-access/#try-a-grant) using **her user ID** in place of the example service ID. Revoke the test key. Record both changes separately.
2. Restore the earlier backup into another isolated database. Check that the operator and server point to the restored copy. Reapply both changes there before starting the test server on the original HTTPS origin. Keep dispatch stopped.
3. Refresh Alice’s original browser. Expect a sign-in prompt and no results. Check the revoked key [over HTTPS](/agent-studio/reference/team-access/#check-a-service-over-https). Expect **Denied** in the sandbox and no catalog access.
4. Only in this exercise, set Alice’s `disabled` flag back to `false`. Refresh the page. Her previous session must still be invalid. Sign in again with her original test passkey. Verify the job ID, results, assignment, review and trace. The service key must still be denied.

## Prepare the queue

Start with the [published booking catalog](/agent-studio/reference/team-projects/#show-the-published-catalog) and a separate database login named `studio_worker` without privileged memberships. Use different identities for provisioning, the HTTPS server and the worker. Stop the server. Run this once in `psql` as the schema owner from the repository root.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\set worker studio_worker
\i team/006_jobs.sql
\i team/007_job_preview.sql
\i team/010_summary_limits.sql
INSERT INTO studio.summary_policy VALUES ('clinic', 7);
INSERT INTO studio.workers VALUES ('studio_worker', 'clinic', 'booking', 'sandbox');
INSERT INTO studio.grants VALUES
  ('clinic', '00000000-0000-0000-0000-000000000003', 'tester', 'booking', 'sandbox'),
  ('clinic', '00000000-0000-0000-0000-000000000001', 'tester', 'booking', 'sandbox');
```

**Existing queue** — If you have applied 006 alone, stop the server and workers and back up the database. As the schema owner, run `\set runtime studio_runtime` with your runtime role and then `\i team/007_job_preview.sql` on its own line. Confirm the transaction committed. This adds a read-only browser lookup under the existing project and evidence permissions. Without 007 you can check status, but readers cannot confirm cancellation from a preview. The earlier server ignores the new function if you roll back.

Apply `team/010_summary_limits.sql` once after 007, even if you only use organization policies. It makes the worker’s pickup decision agree with the stored sharing limit if a policy changes during pickup. Recovery and upload check current policy again. Keep workers stopped during migration. Verify the [effective window](#limit-an-environments-summaries) before restarting. The separate cleanup migrations 008 and 009 are optional.

This lab opts in to sharing summaries for seven days. Omit the summary policy row for status only. The two grants cover Alice and the service account in the permission exercise. Enable the service before testing it. Each worker database login handles one environment. The worker needs a private PostgreSQL service file with an `[agent-studio-worker]` entry for this login. Never put provisioning credentials in the worker or server files.

Restart the [team server](/agent-studio/reference/team-projects/#show-the-published-catalog) with `--jobs` added to the command. This enables the queue for **every organization with a project key on this server**. Omit the flag to disable queue endpoints. Restarting does not clear saved jobs.

## Submit a test in the browser

1. Sign in, open **Details** beside **booking / sandbox** and verify the revision. Choose the **booking** suite under **Scenario or suite**.
2. Choose **Queue test** and check for **Job accepted**. A screen reader can read the scope, selection, version and next step when the receipt gets focus. Acceptance alone does not start a test. Use **Copy receipt** to send those details, the state and the full job ID to the worker operator through a trusted channel. Copy before leaving the panel, especially if you cannot read recent jobs. The receipt omits targets and results. If clipboard access fails, use the selected text under **Copy manually**. Keep the organization key and credentials private.
3. Choose **Refresh queue** to reload the published catalog and see up to 20 recent jobs. For an older request, open **Find a job by ID**, enter the full UUID and choose **Check by ID**. A queued job can have a local scheduled approval. Check with the worker operator before approving it again. **Running** means a worker has claimed it.
4. After the worker finishes, choose **Check status** on its row. Expect two results showing **completed** and **pass** with the demo target. A finished job can also contain failed or inconclusive evaluations. Check execution and verdict separately.

You need `project.read` and `run.start` to submit, `run.cancel` to cancel, and `project.read` and `evidence.read` to see the environment’s results. A tester can cancel another tester’s queued job in that environment. To withdraw a queued request, open **Review cancellation** in the list or check the ID. Compare the scope, ID, version, selection and state with the receipt before choosing **Confirm cancellation**. If you can cancel without reading evidence, use **Find a job by ID → Review cancellation** and verify the scope and ID with the requester. Studio keeps the selection, version and status private during this review. Only queued jobs can be withdrawn. If a worker claims one first, check with the operator. Cancellation cannot stop an active call.

Studio checks current read access before showing shared job details. If you move to another control during lookup, focus stays there and a screen reader can announce the job state and next step. For a running job, listen for **Check again for results**. For a cancellation without evidence access, listen for **Verify this ID with the requester**. The full ID is separate so you can read or select it when ready.

Use **Refresh access** after permission changes. A finished job without a shared summary has an unknown outcome here. Check retention and sharing with your operator.

## Approve a job on the worker

Install the `team` extra on the worker too. From the root of a fresh checkout, run `uv sync --locked --extra team`. If you already use other extras, include those `--extra` flags in the same command to keep them installed.

In a separate worker account, prepare a **dedicated** encrypted workspace. Use a trusted, reviewed checkout of the same project definition. The server never installs code or sends a workspace to the worker. Keep the worker key, organization key and database service file outside workspaces and Git. These example paths assume you already provisioned a private copy of the organization key and the worker service file.

```sh
studio=.venv/bin/agent-studio
export PGSERVICEFILE="$HOME/.studio-worker.conf"
export STUDIO_TEAM_KEY_FILE="$HOME/clinic.key"
worker=$(mktemp -d)
export STUDIO_KEY_FILE="$worker/workspace.key"
"$studio" keygen "$STUDIO_KEY_FILE"
"$studio" init "$worker/workspace" --examples --single-file
```

The two flags reproduce the bundled single-file project. For a [split checkout](/agent-studio/guides/workspaces/#edit-studio-definitions), use a separate trusted clone of the exact published revision in place of this initialization command. Give the worker a persistent private data home. If the published revision differs, review the exact version in Git or a [private export](/agent-studio/reference/team-projects/#recover-a-previous-definition). Put the reviewed definition in the new worker’s `studio.yaml`. Keep the same workspace and keys for recovery. Do not open that workspace in another server.

Replace the sample job ID with the one you approved. Check the selection, target and tool effects before running. The worker uses its own configured target for the entire selection. A real provider can charge for calls and invoke deployed tools.

```sh
job=00000000-0000-4000-8000-000000000000
"$studio" team work "$job" --workspace "$worker/workspace" \
  --organization clinic --project booking --environment sandbox \
  --selection booking --target demo-fixed
```

The command processes one job. Expect a JSON receipt containing `finished` and the two outcomes. No transcript, prompts, audio, provider configuration or tool arguments go to the team server. The worker keeps local evidence in its encrypted workspace. Protect the workspace key separately for ongoing use.

To make a job eligible for [local cleanup](#expire-local-worker-history), choose a retention period when approving it. The default keeps history.

## Run a private case dataset

Only the worker operator can select cases. A team member queues one published scenario. The operator chooses one exact worker-local dataset revision and one target per job. Start with a built-in mock, `demo` or `demo-fixed`. For a configured voice or chat agent, [review the external attempts](#approve-cases-for-a-configured-agent) at the worker. Use a separate job for a second target. Case jobs exclude suites, simulated callers, interruptions, acoustic conditions, decision prefixes, model checks and external evaluators.

1. In the dedicated workspace, follow the [booking case example](/agent-studio/guides/write-a-test/#run-a-versioned-set-of-cases) through **Save revision**. Preview the resolved rows for one target without starting the plan. Check each caller turn and expectation in order. Copy the full revision from [`dataset_preview` or `datasets`](/agent-studio/guides/automation/#case-datasets-and-launch-plans). Stop the workspace server.
2. Have the operator [publish the reviewed template](/agent-studio/reference/team-projects/#publish-and-verify-a-version) from this workspace. Queue `reschedule` at that version. Review the job ID, template and repeat count. The worker uses the published number of attempts for each row. Up to 100 total attempts can run, one at a time.
3. Set `job` to this new ID and `revision` to the 64-character dataset revision. Use the worker environment from [Approve a job](#approve-a-job-on-the-worker).

   ```sh
   "$studio" team work "$job" --workspace "$worker/workspace" \
     --organization clinic --project booking --environment sandbox \
     --selection reschedule --target demo-fixed \
     --dataset booking-days --dataset-revision "$revision"
   ```

Expect two passes. The labels `case-row-1` and `case-row-2` refer to the saved preview in case ID order, starting at one. For example, `day-10` sorts before `day-2`. Row positions can change between revisions. To compare matching cases, use the worker’s local launch history. With [summary sharing](#set-an-organizations-sharing-policy), readers can see the target key, row positions and outcomes. The summary omits the dataset name, revision, case IDs, values and tags. For a [redacted trace](#share-a-redacted-trace), use the shared label such as `--scenario case-row-2`.

To schedule a mock case job, add [both window options](#schedule-one-worker-approval). Check the dataset and exact revision in `team scheduled`. For recovery, keep both dataset options, remove the window options and append `--recover`. Changing the dataset or revision fails. Finish or remove pending case approvals before downgrading the worker. Expiring the runs leaves the source dataset in the encrypted workspace.

If the worker reports **Job state unconfirmed**, check the original job ID. Two local tests interrupted the connection after PostgreSQL saved a change.

- **Running.** After confirming the original worker stopped, [recover on that worker](#recover-without-repeating-a-call). In the first test the worker lost the response to its claim. Studio had staged 12 rows but started no attempts. Recovery kept all 12 run IDs and reported each row as an execution error with an inconclusive verdict.
- **Finished.** Read the saved result. In a second test the database committed the result before the connection dropped. The worker kept the 12 runs without scheduling local expiry, even with `--retain-days 1`. A repeat approval and a recovery attempt both refused to run. Follow the [worker retention guidance](#expire-local-worker-history) and account for that local history separately.

### Approve cases for a configured agent

Use a private interactive terminal. The worker checks standard input and standard error before resolving cases. If either is redirected, the worker stops before a missing value can reveal a case ID. The preview prints resolved cases to standard error. Keep terminal recordings off. Each attempt can send data to the agent and speech services, incur charges and trigger deployed tools.

1. In the encrypted worker workspace, prepare the [two fictional day requests](/agent-studio/guides/write-a-test/#test-a-configured-agent-with-saved-cases) with a dedicated test agent. Check costs, tools and retention. Copy the exact target key from `targets` in `agent-studio project` while serving this workspace locally. Choose the named agent. A saved account alias or active SIP call cannot run a case plan. Stop the local server before starting the worker.
2. Publish the reviewed template and queue it once. Use the [case command](#run-a-private-case-dataset) with the new job ID, template selection, target key and exact dataset revision. Omit the scheduling options.
3. Check the organization, project, environment, published version, summary sharing, target, speech profiles, turns and checks. Multiply rows by the template’s repeat count. For two rows and one attempt each, type `start 2` only if you approve both attempts. Press Enter with no text to decline. The queue stays available for cancellation while you decide. The worker checks the job, sharing and local preview again before dispatch.
4. Check execution and verdict separately. A failed assertion allows the next case to run. An execution error or uncertain cleanup stops the remaining rows. Check the provider record before starting another job. For an unconfirmed result, [recover the original job](#recover-without-repeating-a-call) with the same target and dataset options. Recovery reads existing evidence without another approval or call.

A local PostgreSQL rehearsal ran two Retell web calls and two chats. Each pair passed. In a separate test, the first chat answered correctly and Retell accepted the end request. The test discarded that acknowledgement. Studio kept the passing answer, recorded an execution error and cancelled the second row. Retell confirmed the first chat had ended. After the database rejected each job’s final result, recovery kept the original rows without contacting the removed agents.

## Schedule one worker approval

For a future run, submit a fresh job. Use the same operator approval command with both a start time and an exclusive deadline. The example derives a window from the worker’s clock, opening in one minute and closing in eleven minutes. The scheduled job stays queued on the server. It can still be cancelled there.

```sh
at=$(.venv/bin/python -c 'from datetime import UTC, datetime, timedelta; print((datetime.now(UTC) + timedelta(minutes=1)).isoformat(timespec="seconds"))')
until=$(.venv/bin/python -c 'from datetime import UTC, datetime, timedelta; print((datetime.now(UTC) + timedelta(minutes=11)).isoformat(timespec="seconds"))')
"$studio" team work "$job" --workspace "$worker/workspace" \
  --organization clinic --project booking --environment sandbox \
  --selection booking --target demo-fixed --at "$at" --until "$until"
"$studio" team scheduled --workspace "$worker/workspace"
"$studio" team dispatch --workspace "$worker/workspace"
```

Check the approved job ID, selection, target, revision and UTC times in the list. Before the start, dispatch prints **No job due.** An idle dispatch can also remove worker history that you previously set to expire. Run that last command again within the window. Expect a receipt for the first due job. Each invocation handles at most one approval. Dispatch does not install a background process. For unattended operation, invoke it periodically from the worker’s own scheduler with the same trusted environment and private files. Keep the machine’s clock accurate. Use whole seconds and an explicit UTC offset. The worker checks the window before staging and after the database confirms the claim. A late confirmation leaves a running job for recovery without calling the target. The deadline limits dispatch of the job as a whole. An ongoing run may finish later.

Approvals stay in the worker’s encrypted workspace. The approved target is a configured **name**. Changing its provider, destination, credentials or tools can change what happens. Remove the approval before any configuration changes. Keep unattended workers isolated from interactive workspaces.

```sh
"$studio" team unschedule "$job" --workspace "$worker/workspace"
```

This removes a pending local approval. It does not cancel the server job or stop a running worker. A second approval cannot replace an existing schedule in the same workspace. Another explicit manual approval can start a queued job sooner. Restrict access to worker accounts.

Dispatch removes the approval before trying to start the job. It checks the server state, current grants, encrypted request, approved revision and local configuration again. An expired window, missing key, connection problem or mismatch can consume an approval without starting a run. Check the original job ID before scheduling again. Recover a running job using the procedure below. Never schedule a replacement simply because the worker disconnected.

### Check the window before leaving a worker unattended

Use separate jobs on `demo-fixed` in a disposable team and encrypted worker workspace. Give yourself enough time to check each approval before it starts. Use the worker’s clock and inspect the original IDs on the server after every dispatch.

| Change before dispatch | Expected result |
| --- | --- |
| Run `unschedule`, then wait until the start | The local list omits the approval. The server still shows a queued job. |
| Wait until after the deadline | The worker reports expiry and consumes the approval. The job stays queued. |
| Cancel the job on the server | Dispatch cannot claim the cancelled job. |
| Remove the submitter’s start permission | The server cancels the job when the worker tries to claim it. |
| Edit the worker’s copy of the published YAML | The revision check stops the launch. Restore the reviewed copy before testing another job. |

Expect zero new local runs in all five cases. Cancel any leftover queued jobs on the server. Then approve a fresh job and dispatch within the window. Check that only one suite ran and a second dispatch reports **No job due.** With [summary sharing](#limit-an-environments-summaries) disabled before pickup, only the worker has the result. After restoring a worker backup, inspect `team scheduled` and remove old approvals before enabling dispatch.

### Check recovery on separate hosts

Use an isolated test queue and the `demo-fixed` target. Back up the encrypted workspace. Protect the worker and organization keys separately. Stop the original worker before using a restored copy. Check the server’s job state and compare the ID, revision and approval window with the worker’s records before dispatch. Restoring an old queue alone can make completed work look eligible again.

In a local rehearsal, a PostgreSQL 19 queue and two workers ran on separate Ubuntu virtual machines on one Mac. Each used a separate disk. The workers verified the database certificate. The test used a private 12-row dataset with eight expected passes and four deliberate failures.

- **Worker restart.** The worker refused early dispatch. Its virtual machine stalled on restart. A copy of the stopped disk retained the scheduled approval and zero runs. With the original worker offline, the restored worker dispatched once inside the window. Another dispatch and repeated approval added no runs.
- **Database outage.** PostgreSQL stopped after the second worker claimed a job. When the database returned, the server showed **Running**. Recovery rejected another worker and an incorrect dataset revision. The original worker recovered all 12 results. Its 24 run IDs across two jobs stayed the same. Local expiry for the interrupted job began only after confirmation.
- **Older backup.** An isolated database restore returned two finished jobs and the interrupted job as **Queued**. The queued ID was ineligible for `--recover`. The test checked the prior run IDs and repeated the exact mock approval on a copy of the original workspace. All three receipts matched and no new runs appeared.

For a paid or external target, stop if you cannot reconcile the queue, worker history and provider record. A queued ID in an older backup is insufficient evidence that the call never started.

## Submit from a service

Use a current [service credential](/agent-studio/reference/team-access/#rotate-a-service-key-with-the-cli) in the client terminal. Pause the rotation exercise after issuing the first key and before revoking it, or substitute another active key file below. Keep the origin and key file under operator control. Replace the version and revision with the current catalog values. Generate **one** new job UUID for each deliberately new test.

```sh
studio=.venv/bin/agent-studio
origin=https://studio.test:8766
file="$keys/old"
"$studio" team catalog clinic booking sandbox --origin "$origin" --file "$file"
job=$(.venv/bin/python -c 'import uuid; print(uuid.uuid4())')
version=1
revision=replace_with_catalog_revision
"$studio" team submit clinic booking sandbox "$job" booking \
  --version "$version" --revision "$revision" --origin "$origin" --file "$file"
"$studio" team recent clinic booking sandbox --origin "$origin" --file "$file"
"$studio" team status clinic booking sandbox "$job" --origin "$origin" --file "$file"
```

Expect `accepted` on submission. Use status to learn the current state. To withdraw the job before approval, use `team cancel` with the same arguments as `team status`. Exit 2 means the operation could not be confirmed. Recheck the scope, permissions, publication and server configuration.

A successful cancellation returns the job `id` and `state` of `cancelled`. The server includes `version` only when you have both `project.read` and `evidence.read` in that environment. This also applies when you repeat a cancellation. Update CLI and MCP clients before the server. Older clients require a version and can report an unconfirmed cancellation even when it succeeded. Retry with the updated client and the same job ID.

For [team MCP](/agent-studio/reference/team-access/#check-a-service-over-https), pass `organization`, `project` and `environment` to every tool. For HTTPS use the same service bearer credentials, no cookies or Origin header, and POST JSON with `Content-Type: application/json` under `/v1/jobs/clinic/booking/sandbox/`.

| MCP tool | Additional arguments | HTTPS suffix and body |
| --- | --- | --- |
| `recent_jobs` | None | `recent` with `{}` |
| `submit_job` | `job`, `selection`, `version`, `revision` | `{job}/submit` with selection, version and revision as JSON |
| `job_status` | `job` | `{job}/status` with `{}` |
| [`job_trace`](#share-a-redacted-trace) | `job` | `{job}/trace` with `{}` |
| `cancel_job` | `job` | `{job}/cancel` with `{}` |

## Set an organization’s sharing policy

New organizations share job status and queue metadata only with authorized readers. To share a summary of selection, revision, target and scenario outcomes, the schema owner sets a period of 1 to 3,650 days. This applies to every environment in the organization. The worker checks at pickup and the database checks again when saving. The shorter of the pickup and publication periods sets a fixed expiry measured in 24-hour days from publication. A job claimed with sharing off stays private even if you enable sharing before recovery.

```sql
INSERT INTO studio.summary_policy VALUES ('clinic', 7)
  ON CONFLICT (org) DO UPDATE SET days=excluded.days;
```

Use zero to disable sharing. This immediately hides saved summaries on subsequent reads. Re-enabling can reveal unexpired summaries again. Changing the period only affects future publications. An already downloaded summary cannot be recalled. The worker can still inspect its local results. If policy changes during a job and the upload is refused, use recovery under the current policy.

## Limit an environment’s summaries

After [applying migration 010](#prepare-the-queue), the schema owner can narrow the organization’s window. Existing organizations keep their settings until you add a limit.

```sql
INSERT INTO studio.summary_limits VALUES ('clinic','booking','sandbox',2)
  ON CONFLICT (org,project,environment) DO UPDATE SET days=excluded.days;
SELECT days FROM studio.summary_windows
 WHERE (org,project,environment)=('clinic','booking','sandbox');
```

Expect `2` with the seven-day example. With no organization policy there is no row and no uploads. A limit between zero and 3,650 days can only shorten the organization’s window. The worker uses the shorter of the periods at pickup and publication. Recovery cannot turn a status-only pickup into an upload. If an upload is blocked while a test runs, follow [recovery](#recover-without-repeating-a-call).

Zero hides summaries immediately on subsequent reads, including the browser’s receipt lookup. A positive change leaves existing expiry dates intact. Removing the limit restores the organization setting and can reveal unexpired summaries again. Status, the selected test and queue metadata remain visible to authorized readers. If the deployment needs these restrictions, keep the service stopped during rollback to a schema without them.

## Review a shared result

This optional browser workflow lets two signed-in people review the same finished job. The decision applies only to that job and the results it shared. It leaves the worker’s grades, release gates and [local change reviews](/agent-studio/guides/changes/#record-an-optional-human-review) alone.

### Enable one environment

Start with the [queue](#prepare-the-queue), the seven-day organization policy and the [two-day sandbox limit](#limit-an-environments-summaries) above. Stop the team server and workers and back up the database. Run migration 012 once after 010 in `psql` as the schema owner. The independent GitHub receipt migration 011 is optional.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\i team/012_job_reviews.sql
UPDATE studio.summary_limits SET reviews=true
 WHERE (org,project,environment)=('clinic','booking','sandbox');
INSERT INTO studio.principals (org,id,kind)
 VALUES ('clinic','00000000-0000-0000-0000-000000000004','user');
INSERT INTO studio.grants VALUES
 ('clinic','00000000-0000-0000-0000-000000000004','reviewer','booking','sandbox');
```

Expect one updated environment. No updated row means you still need an environment limit. Restart with the same project key and `--jobs`. [Invite the reviewer](/agent-studio/reference/passkeys/#invite-a-user) with the ID ending in `004` and label `bob`. Use separate browser profiles for Bob and Alice.

### Check the decision

1. In each profile, open **Details** for the sandbox and choose **Check status** on the same finished booking job. Compare the full job ID, target, version, revision and results. Initially expect **Human review · No decision**.
2. As Bob, choose **Needs work** under **Review outcome** and select **Save review**. Saving replaces the current decision.
3. As Alice, choose **Check status** again. Expect **Human review · Needs work** beside the original results. The default tester can read this decision. Saving also requires `evaluation.grade`. The [reviewer role](/agent-studio/reference/team-access/) has both read permissions and can save. Service clients cannot read or write human decisions.
4. Optionally, as Bob, choose **Clear decision** and select **Save review**. Check the status again as Alice. Expect **Human review · Cleared** with the latest revision and time.

If two reviewers save the same revision, only one decision is recorded. Choose **Check status** on that job before deciding whether to change it. If access changed or the response was lost, refresh the queue and check the same job ID. Studio never retries a save automatically. A human decision never starts another test.

Reviews are off by default. Setting `reviews=false` hides decisions on later requests. A decision is also hidden whenever the summary is unavailable. Restoring the settings can reveal an unexpired decision. [Removing the summary](#remove-expired-summaries-manually) also removes the decision. Protect any backups and copies.

### Assign a reviewer

Use this optional step to agree who will look at a finished result. Any authorized reviewer can still save a decision. Assignment never changes access, a verdict or a release gate. Studio sends no notification.

Start with Alice and Bob above. Have Bob enroll a passkey first. Stop the server and workers and back up the database. Apply 014 once after 012 as the schema owner. Trace sharing is optional. In this disposable example, Alice keeps her tester permissions and gets `access.manage` in the booking sandbox. Reserve this permission for trusted coordinators.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\i team/014_review_assignments.sql
UPDATE studio.summary_limits SET assignments=true
 WHERE (org,project,environment)=('clinic','booking','sandbox') AND reviews;
INSERT INTO studio.roles VALUES ('clinic','coordinator','{access.manage}');
INSERT INTO studio.grants VALUES
 ('clinic','00000000-0000-0000-0000-000000000003','coordinator','booking','sandbox');
```

Expect one updated environment. Restart as above.

1. As Alice, choose **Check status** on a finished job with a shared summary. Enter `bob` under **Reviewer account label** and choose **Assign reviewer**. Use the part before `@` in the reviewer’s sign-in label. Studio checks that this person can read and grade in the same environment.
2. Expect **Assigned to bob**. A screen reader can announce the current human decision and assignment with the job state. Use **Copy receipt** to pass the job ID to Bob through an approved channel. The copied text omits the assignment and decision.
3. As Bob, check that job ID and look for **Assigned to you**. Save a review if appropriate. Other readers see the assignment status. Only coordinators can see someone else’s label.
4. As Alice, check the job again. Enter another eligible label and choose **Change reviewer**, or choose **Unassign**. The decision stays in place.

If the assignment changed or a reply was lost, refresh the queue and check the same job before trying again. Check the label, passkey and environment permissions with the operator. If a reviewer loses eligibility, Studio hides their label and shows **Assigned reviewer unavailable**. Unassign them to prevent the assignment returning when access is restored. A [passkey reset](/agent-studio/reference/passkeys/#recover-a-lost-or-exposed-passkey) clears their assignments and invalidates pending edits.

Assignments default to off. Setting `assignments=false` or disabling reviews hides them on the next read. Re-enabling can reveal a saved assignment while the summary is available. Removing or replacing the summary deletes its assignment.

## Share a redacted trace

A worker operator can attach one [redacted trace file](/agent-studio/guides/verification/#exchange-a-redacted-trace-file) to a finished job with a shared summary. Use it to inspect event order and turn boundaries. The file omits conversations, audio, tool names and values, grades and local run IDs. The trace ID can link copies of the same file. The job identifies the scenario and attempt. Check that this information is appropriate for **every** user and service with both `project.read` and `evidence.read` in the environment.

### Allow trace sharing in one environment

Leave this off unless you want operators to share traces. Start with the [queue](#prepare-the-queue) and a positive [environment limit](#limit-an-environments-summaries). Stop the team server and workers. Back up the database and keep the organization key separately. As schema owner in `psql`, apply migration 013 once after 010. It works with or without shared reviews.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\set worker studio_worker
\i team/013_job_traces.sql
UPDATE studio.summary_limits SET traces=true
 WHERE (org,project,environment)=('clinic','booking','sandbox');
```

Expect one updated row. If none changed, check the environment limit. Restart the server with the same project key and `--jobs`. No trace is attached automatically.

### Preview one attempt and confirm

Use the [original worker](#approve-a-job-on-the-worker) with the same encrypted workspace, job ID and keys. Use the finished `booking` suite in this example. Check the full scope, version, job ID, scenario, attempt and event list in the private terminal.

```sh
"$studio" team share-trace "$job" --workspace "$worker/workspace" \
  --organization clinic --project booking --environment sandbox \
  --scenario confirm --attempt 1
```

Expect `shared` to be false and a top-level `revision`. To share that exact preview, repeat the command with `--confirm` followed by the 64-character preview revision. Expect `shared` to be true. A retry with the same file returns the same result. A different trace cannot replace it. Neither step starts a test. Only a recorded attempt with events can be shared.

If confirmation fails or the reply is lost, preview the same job again. Check the worker assignment, local history, summary expiry and policy. A changed result requires a fresh preview. After local cleanup ask an authorized reader to check the job instead of starting another run.

### Inspect the shared events

Choose **Check status** on the job, then **View shared trace** and **Inspect events**. Expect event numbers, types, turns and parent links. **Download redacted trace** checks access again and saves only the file. The ordinary receipt, service status response and human review omit the file.

If access changes while the preview is open, the download can fail with **Trace unavailable**. The preview closes. Once the queue refreshes, choose **Check status** on the same job. If only trace sharing was disabled, the summary and any permitted review are still available. You do not need another run.

For a [service client](#submit-from-a-service), use the same job ID and key file.

```sh
"$studio" team trace clinic booking sandbox "$job" --origin "$origin" --file "$file"
```

Expect `id`, `scenario`, `attempt` and `file`. Only the `file` object is a valid workspace import. An unavailable attachment, missing access or expired summary returns exit 2. Check access and status before retrying.

Set `traces=false` on the same environment row to hide attachments on subsequent requests. Removing either read grant also stops new reads. The summary’s expiry applies even if the trace was attached later. Re-enabling access can reveal unexpired files. [Clearing the summary](#clear-expired-summaries) deletes the attachment. Existing previews, downloads, independent workspace imports and backups can outlive access. Protect those copies separately.

## Remove expired summaries manually

An expired summary becomes unreadable through the server. To clear stored ciphertext, first check the affected rows as the schema owner. Confirm the organization and backup before running the update.

```sql
SELECT count(*) FROM studio.jobs
 WHERE org='clinic' AND result IS NOT NULL AND expires_at<=now();
UPDATE studio.jobs SET result=NULL
 WHERE org='clinic' AND result IS NOT NULL AND expires_at<=now();
```

This leaves job IDs, selections and status in place for safe retries. It does not remove local worker history or backups.

## Clear expired summaries

To opt into automatic cleanup, first apply [migration 008](/agent-studio/reference/team-access/#apply-a-retention-policy). After migration 007, run the following once as the schema owner with the server’s actual login.

```sql
\set ON_ERROR_STOP on
\set runtime studio_runtime
\i team/009_summary_retention.sql
```

Review the expired row count above and verify the backup. The following policy permits permanent deletion of expired summary ciphertext for the example organization. It leaves the request history setting alone.

```sql
INSERT INTO studio.retention_policy (org, clear_expired_summaries) VALUES ('clinic', true)
  ON CONFLICT (org) DO UPDATE SET clear_expired_summaries=true;
```

Start the team server with both `--jobs` and `--retention`. The server clears up to 1,000 expired summaries per pass, earliest expiry first, in a separate transaction from request cleanup. The runtime can also invoke the function directly. Repeat the count to verify progress. For `Team summary cleanup failed`, check migration 009, role grants and database availability. The next pass retries. Set `clear_expired_summaries=false` to disable future clearing. Switching off sharing alone leaves unexpired ciphertext in place.

## Expire local worker history

On a dedicated encrypted worker, add `--retain-days 7` to **one** approved `team work` command to allow removal of its local runs after seven days. Use 1 to 3650 days. You can include it with `--at` and `--until`. Check `retain_days` in `team scheduled` before dispatch. Omit the option to keep history. Scenarios and submitters cannot set it.

The period starts when the server confirms the result. **Reaching the deadline alone deletes nothing.** The worker removes eligible history only when an operator runs `team prune-worker --apply` or `team dispatch` finds no job due. The team server’s `--retention` setting controls separate server data.

A rejected or unconfirmed result keeps its local evidence. If you need `--recover`, specify the period again on that command. If the worker reports **Job finished. Local retention unconfirmed**, check the job and preserve the workspace. Do not launch a replacement.

With your worker key still configured, stop dispatch and preview the next batch. To test, use the fictional booking suite and a disposable workspace. Wait until its retention period ends.

```sh
"$studio" team prune-worker --workspace "$worker/workspace"
```

Expect one eligible launch, zero removed and zero held. Review the backup and server status first. To remove this batch without dispatching a job, repeat the command with `--apply`. With no other jobs due, the next `team dispatch` also applies one batch automatically. Studio installs no background process.

Each pass inspects up to ten expired launches, oldest first. The counts refer to whole launches. A pin, case source, change review, triage entry, additional grade, busy run, recording or non-worker member holds the entire launch for another day. The worker keeps the request IDs to prevent replay. Check the server by job ID after cleanup. The queue, shared summary policy, other jobs and backups are independent. Removal is permanent in the active workspace. It cannot recover disk space in every storage configuration.

Keep dispatch stopped when restoring a backup. Reconcile the queue with the worker and check expired history and pending approvals before resuming. Before rolling back to an older worker, remove scheduled approvals that use `--retain-days`. Older workers cannot enforce expiry.

### Check worker retention after 24 hours

Use a disposable queue and a fresh encrypted worker with the two-scenario `booking` suite. Keep the workspace and its separate key in private locations that will last through the test. If you plan to compare [shared summaries](#set-an-organizations-sharing-policy), check the organization and environment policies **before** the first job starts. Both must keep the earliest summary available through your planned comparison. For example, allow at least four days if you will check three days after the first result is published.

1. [Submit three jobs](#submit-a-test-in-the-browser) with distinct IDs. [Approve them](#approve-a-job-on-the-worker) one at a time on `demo-fixed` in the same worker workspace. Omit retention on the first. Add `--retain-days 1` to the second and third approvals. Wait for each `finished` receipt and note the time.
2. Stop dispatch and wait for the worker to exit. Set `STUDIO_PORT` to an unused local port in both terminals. In the worker terminal, run `"$studio" serve "$worker/workspace"` with the worker key configured. In the other, use `.venv/bin/agent-studio runs` to find the two newest runs. Check that `.venv/bin/agent-studio show RUN_ID` lists both under `launch.ids`. Pin one with `.venv/bin/agent-studio pin RUN_ID`. This replaces any previous baseline for that scenario.
3. Stop the local Studio server. Back up the workspace and keep its key separate. Make fresh copies for the cleanup checks. For each copy, set `worker` to the parent of its `workspace` directory. Keep the original `STUDIO_KEY_FILE` setting. Confirm `"$studio" team scheduled --workspace "$worker/workspace"` returns `[]`. Run the preview above and stop if the counts differ.

| When you check | Expected local result |
| --- | --- |
| Before the first expiry | Six runs. Preview reports zero eligible and zero held. |
| At least 24 hours after the final confirmation | Preview reports one eligible, one held and zero removed. All six runs are still present. |
| Immediately after cleanup | Four runs remain. Both runs from the first job and both from the pinned job survive. The next preview reports zero eligible and zero held. |

After expiry, run `"$studio" team prune-worker --workspace "$worker/workspace" --apply` on one copy. On the other, confirm the schedule is still empty before running `"$studio" team dispatch --workspace "$worker/workspace"`. Dispatch can start an approved job if one is due. Both cleanup methods should remove one launch. Idle dispatch also prints **No job due.** Reopen each copy separately to check the remaining runs. On the team server, check all three jobs by ID and compare any shared summaries with the original results.

If an [older queue backup](#check-recovery-on-separate-hosts) shows a completed job as queued or running, keep dispatch stopped. In a local rehearsal, the original worker still had the retry receipt after cleanup. It refused to repeat the job and could no longer supply the removed results. A fresh workspace lacks that protection. Reconcile the worker, queue and any provider records before approving further work.

## Retire a dedicated worker workspace

The server’s summary policy does not delete transcripts, recordings or approvals in the worker workspace. For a short retention window, dedicate a workspace and a private workspace key to one job. Keep them available until the server confirms the result and your retention period ends.

1. Stop new approvals and dispatch on this worker. Confirm no process is still running. Check `team scheduled --workspace "$worker/workspace"` for remaining approvals.
2. Check each job ID on the server. Keep the original workspace, key and login for any unconfirmed or running job. [Recover it](#recover-without-repeating-a-call) before retirement. Reconcile provider actions separately.
3. Once the jobs are finished or cancelled and no approvals remain, follow your organization’s disposal policy for the dedicated workspace, its own key and backup copies. Keep the shared organization key and the queue records. Other jobs and their retry checks still need them.
4. Recheck the finished job by ID. A shared summary and its human review remain available until their own policy hides or clears them. Local evidence cannot be recovered from a summary.

A local exercise used three isolated Linux workers on one machine with separate logins and encrypted workspaces. Two competed for one approval. Only one ran it. After retiring that worker’s temporary storage, resubmitting the same request ID preserved the result and review. The other worker could not run the job again. A separate environment with sharing off uploaded no summary.

## Recover without repeating a call

- **Test was not queued** — The server rejected this submission. Review the refreshed catalog and select a test again. If the catalog did not reload, choose **Refresh queue**.
- **Submission unconfirmed** — Use **Copy unconfirmed receipt** and ask the operator to check the ID before approval or retry. Use **Refresh queue** or query the same ID. **Retry same request** keeps the original ID, selection, version and revision even if you close Details or switch environments. This recovery is in memory for this tab. If **Refresh access** loses its connection, choose **Retry**. Only the same verified sign-in and scope can recover the request. Save the ID before reloading or signing out. Losing access clears the retry. **New request** discards this retry and assigns another ID on submission. Both jobs could run if approved. A changed selection cannot replace a saved request. If the catalog changed, check the original job before creating another.
- **Queued** — Check worker permissions, the approved selection, the local revision and the target configuration. The worker checks the submitting principal’s current grants and any service key at pickup. A lost grant or revoked service key cancels the waiting job. Signing out of a browser does not cancel submitted work.
- **Running after a crash** — Confirm the original worker stopped. Use the original worker login, encrypted workspace, ID, scope, selection and target. Remove `--at` and `--until` from the original `team work` command if present, then append `--recover`. This reads staged runs and publishes their original outcomes without invoking a target. A later local regrade does not change that summary. An interrupted execution can be marked error with an inconclusive verdict. A missing local launch needs investigation. Never infer that a provider call did not occur.
- **Provider disconnected** — A finished job can show an execution error with an inconclusive verdict. Check the worker’s local evidence and provider logs for effects before considering a new job. A missing reply is no guarantee that a tool did nothing.
- **Result unconfirmed** — Query status. If finished, use the saved result. If still running, use recovery. Do not delete the workspace or queue row to retry.

For a hosted call, verify termination separately. Check the provider’s call log before attempting another job. After recovery, stop worker access to the dedicated workspace before opening it locally in Studio. Use **Refresh call details** for the original attempt when available. Keep call IDs, recordings and account details out of shared reports.

A disposable PostgreSQL worker stopped after the greeting during an authorized [Juniper Pizza web call](/agent-studio/guides/vapi-pizza/). Recovery kept one local run with its greeting, caller event and receipt. It made no provider requests. The finished job reported an execution error and an inconclusive verdict. Resubmitting the same ID returned `accepted`. A status check returned the saved result. A separate read confirmed the call had ended with no tool requests. This tested worker loss on a live call. A provider outage can behave differently.

A separate PostgreSQL 19 worker ran an authorized [Retell web call](/agent-studio/guides/retell/). After the greeting and the first caller event, the operator verified the temporary agent and active call ID, then used [Stop Call](https://docs.retellai.com/api-references/stop-call) outside Studio. Retell confirmed `ended` with `manual_stopped`. The database rejected the final result commit in this test. The job remained **Running** and the worker kept its local evidence. After removing the temporary agent and restoring database access, recovery published **Error** and **Inconclusive**. Resubmitting the same request ID returned `accepted`. A status check returned the saved result. Local expiry was scheduled only after the successful commit. This checks an intentional disconnect. An outage could also prevent status or termination checks.

In a separate [local SIP bridge test](/agent-studio/guides/livekit/#rehearse-a-local-sip-bridge), PostgreSQL rejected each worker’s final result transaction. One job had a passing spoken reply. The other lost the far end mid-sentence. Both jobs still showed **Running**. Each worker kept one encrypted run without scheduling expiry. Running the original command with `--recover` and `--retain-days 1` preserved the pass and the inconclusive error. Both workers scheduled local expiry only after confirmation. They needed no LiveKit or speech settings for recovery. Neither sent audio again.

See the [worker trust boundary](/agent-studio/reference/threat-model/#team-workers) before using anything beyond the disposable exercise. This preview has no bundled background service, automatic job cleanup or shared transcript viewer.
