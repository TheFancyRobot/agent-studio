---
title: Gate a change in CI
description: Check the original results of a single suite and report counts without copying its evidence to GitHub.
sidebar:
  order: 6
---

Use a gate when a decision needs to cover exactly one launch. A [change reference](/agent-studio/guides/changes/) can group many experiments. The gate uses only the runs created together by one request, even if another run has the same reference.

For scenario-level differences between two requests, [compare launches](/agent-studio/guides/regressions/).

## Try a passing and a failing gate

[Start Studio with the example scenarios](/agent-studio/guides/quickstart/#try-the-examples). Use a second terminal from the repository root.

```sh
.venv/bin/agent-studio run booking --target demo-fixed --change fix-17 --gate
.venv/bin/agent-studio run booking --target demo --change fix-17 --gate
```

The first command passes both scenarios and exits 0. The second exits 1. It reports only this information.

```json
{"decision":"block","policy":"block","passed":1,"failed":1,"incomplete":0,"pending":0}
```

`--gate` starts a fresh automated test and waits for every member. It rejects `--manual`, `--key` and `--wait`. Retrying starts new runs and can incur charges. For safe retries, [use a launch key](/agent-studio/guides/automation/) and inspect the existing launch instead. Set a timeout on your CI job.

## Read a decision

Open any run in the suite and choose **Check merge gate** under **Triage, reports and baseline** in Evaluation. Refresh while members are pending. Use `agent-studio verification RUN_ID`, MCP `verification` with `id`, or `GET /api/runs/{id}/verification` for the same snapshot. Look at `decision` and `pending` when polling. The read command exits successfully when the request succeeds, including for a blocked decision.

| Condition | Decision | Final exit from `--gate` |
| --- | --- | --- |
| Any verified failure, including one with an execution error | block | 1 |
| Other runs still active and no failure | pending | Keep waiting |
| No failure, with incomplete evidence | block by default, or warn | 2 for block, 0 for warn |
| Every run completed and passed | pass | 0 |

Inconclusive or unjudged evaluations, interrupted grading and unsuccessful execution count as incomplete unless the run failed a required evaluation. A failed connection to Studio or a rejected launch exits 2 regardless of policy. Inspect local service logs for details. The existing `--wait` still prints full results and uses strict exit codes.

Each member keeps its original outcome. Rejudging changes the latest evaluation in history without rewriting the gate. Launch the suite again to verify new criteria. Older runs without launch membership have no gate and remain available for inspection.

## Preview and publish a launch report

Open a finished run and choose **Preview report** under **Triage, reports and baseline** in Evaluation. Wait for every member of the launch to finish, even if a failure has already blocked the gate. The built-in preview shows the original decision, policy and four counts as JSON. Rejudging or adding a triage note leaves this report unchanged.

By default there is no delivery option. A server operator can [enable a reporter or integration](/agent-studio/reference/plugins/#render-and-deliver-launch-reports). Review the exact text, the integration name and version, and the destination configured by the operator. A custom reporter can change or omit counts. Compare the reporter text with the original decision and counts above it. In the API, compare `text` against `gate`. Only the report text and request ID go to the integration.

Check **Official decision** separately from **Exact outgoing text**. The destination label comes from the server operator. If you see **Destination unknown** or the label is unfamiliar, choose **Cancel** and confirm the recipient with the operator. A changed destination label or integration requires a fresh preview. Check for an earlier delivery first because a different label changes the request ID.

- Close the preview to leave without sending. Choose **Publish report** only when you intend to share this text. An acknowledgement means the integration accepted the request. Check the destination to verify delivery.
- If the preview expired, reopen it and check the text again. If a request timed out or the connection was lost, check for the request ID at the destination **before** trying again. Studio never retries automatically.

From a terminal run `.venv/bin/agent-studio preview_report RUN_ID`. When an integration is enabled the response includes a request ID and single-use token. To send a reviewed report use `.venv/bin/agent-studio publish_report RUN_ID TOKEN` with the same run ID. Keep the token private and out of CI logs. It expires after five minutes, on server restart, or when displaced by 100 newer previews. See the [automation reference](/agent-studio/guides/automation/#rest-reference) for REST and MCP.

### Rehearse a lost acknowledgement

Use an isolated test destination with persistent request IDs and the fictional booking suite. Keep the default JSON report. For this exercise the receiver must be able to close the connection after storing the first request and before replying.

1. Preview one member’s report. Verify that the receiver has no delivery yet. Save the request ID privately.
2. Publish once. Expect **Delivery unconfirmed**. Check that the receiver stored the exact preview text once under that ID. A second attempt with the consumed token must fail without contacting the receiver.
3. Restart Studio and the test receiver. Preview the other member of the same launch. With the same text, integration and destination label, expect the original request ID and a fresh token. If the ID changed, stop and check the configuration before sending anything.
4. Only in this disposable exercise, publish the second preview. Verify that the receiver acknowledges the duplicate and still stores one report.

A loopback HTTP receiver with a SQLite table keyed by request ID passed this exercise. A second test used an HTTPS receiver on a separate virtual machine. After both sides restarted, an unused token from before the restart failed. A fresh preview kept the same text and request ID. Publishing it sent a second request. The receiver stored one report. Both machines ran on one workstation. Verify duplicate handling at your own destination before enabling delivery.

## Configure incomplete evidence

Set `STUDIO_GATE_POLICY` on the **server** before starting the project. The default blocks incomplete evidence. For example, to allow a warning only for an exploratory suite named `discovery`, start a new server like this.

```sh
STUDIO_GATE_POLICY='{"incomplete":"block","suites":{"discovery":"warn"}}' \
  .venv/bin/agent-studio serve ../booking-lab
```

Allowed values are `block` and `warn`. Suite names are exact and case-sensitive. The project default applies to individual scenarios and other suites. Invalid settings prevent startup. Correct or unset the variable and restart. Policy changes apply to new launches. A warning can allow a merge despite missing evidence or a provider outage. Keep release suites on `block`.

## Report to GitHub Actions

The [application workflow](https://github.com/TheFancyRobot/agent-studio/blob/main/.github/workflows/app.yml) runs a credential-free demo in a temporary encrypted workspace. The existing application check uses the command's exit status. It appends the decision, policy and counts to the [job summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary). No additional write permission is needed.

For your own trusted job with Studio already running, select the suite and a target that actually exercises the revision. To publish counts, use the following step. To report just the check status, replace the final redirect with `> /dev/null`.

```yaml
- name: Check booking behavior
  run: |
    .venv/bin/agent-studio run booking --change "$GITHUB_SHA" --gate >> "$GITHUB_STEP_SUMMARY"
```

Configure your repository rules to require the job if it should block merging. A change label does not attest which code a remote agent ran. Never expose live accounts, private evidence, trusted workers or credentials to an untrusted pull request. Keep the workflow, gate policy and target configuration under trusted control. See [GitHub's secure use guidance](https://docs.github.com/en/actions/reference/security/secure-use).

## Check an approved revision

Use `agent-studio github-check` in a trusted GitHub.com Actions job when the same workflow may retry against a persistent workspace. The command requires a running local Studio service and a reviewed approval in `STUDIO_GITHUB_APPROVAL`. It needs no GitHub token. It returns a process exit code for the calling job. It does not create a separate GitHub check, change repository rules or send a comment.

1. Review the repository, exact commit under test, suite, target configuration and tool effects. For a [pull request event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request), GitHub normally sets `GITHUB_SHA` to the test merge commit. Use the full lowercase 40 or 64 character ID. A commit label cannot verify a running deployment.
2. In a private terminal, inspect the reviewed workspace with `agent-studio project`. Copy the top-level `revision` for the test definition. Check `gate_policy` for the suite override or project default. Keep the full project output out of CI logs.
3. Store an approval as a protected environment secret called `STUDIO_GITHUB_APPROVAL` in your trusted workflow environment. Replace the sample repository ID, commit and revision with the reviewed values. The revision below matches a new workspace initialized with `--examples`. The default policy requires complete evidence and the default report prints nothing.

```json
{
  "repository_id": "123456",
  "commit": "0123456789abcdef0123456789abcdef01234567",
  "revision": "0f1874f2bc8f89e6c8e94763291659f85051b1934cf94bc146252e148e1f283e",
  "suite": "booking",
  "target": "demo-fixed",
  "incomplete": "block",
  "report": "status"
}
```

Use this step after starting the reviewed service in a job with the protected environment selected and a timeout. To share only the decision, policy and counts, set `report` to `counts`. To allow a warning, set `incomplete` to `warn` in both the approval and the server policy for the suite.

```yaml
- name: Check approved suite
  env:
    STUDIO_GITHUB_APPROVAL: ${{ secrets.STUDIO_GITHUB_APPROVAL }}
  run: .venv/bin/agent-studio github-check >> "$GITHUB_STEP_SUMMARY"
```

Expect exit 0 on pass or an allowed warning, 1 on a verified failure and 2 for a blocked incomplete evaluation or an unavailable check. On an approval error, verify the repository ID, commit, project revision, suite and policy before retrying. Check the workspace for an existing launch after a lost response.

The [GitHub run ID](https://docs.github.com/en/actions/reference/workflows-and-actions/variables) stays the same across attempts. Studio uses the repository ID, workflow run ID and suite name as the retry key. A repeated request reads the original decision in the same workspace. A changed target or commit conflicts with the saved request. By default a new workflow run, separate workspace or fresh hosted runner can start new calls. Use one target per suite per workflow run. Keep the reviewed target configuration and credentials stable from approval through dispatch. Studio checks the current integration revision on dispatch. An integration edit between the preflight read and dispatch rejects the request. After a server restart, a rerun reads the current revision and can recover the original receipt without launching again.

The repository demo automatically supplies the current commit only for an isolated, credential-free target. It verifies that a retry reuses the two original runs. The job then adds a required manual check in the disposable workspace. A stale approval and a policy mismatch each exit 2 without a report or new runs. A separate approval for the revised definition and the suite's `warn` policy exits 0 and reports one pass and one incomplete run. For real approvals, keep the approval and workflow outside the control of the code being tested. Environment values are assertions by the runner. Anyone controlling the runner or local API can bypass this CLI check.

### Rehearse a local upgrade

For a local upgrade rehearsal, start a disposable Studio workspace initialized with `--examples`. Use the sample `STUDIO_GITHUB_APPROVAL` above with `"report": "counts"` and no `organization` field. Keep real credentials out of this exercise. In a private test shell, match the repository ID and commit to the approval.

```sh
export GITHUB_ACTIONS=true GITHUB_SERVER_URL=https://github.com
export GITHUB_REPOSITORY_ID=123456 GITHUB_SHA=0123456789abcdef0123456789abcdef01234567
GITHUB_RUN_ID=109 .venv/bin/agent-studio github-check
```

1. With `demo-fixed`, expect exit 0 and two passes. Change only the approved target to `demo` and run the check with `GITHUB_RUN_ID=110`. Expect exit 1, one pass and one failure.
2. Counts omit IDs. Record the four Studio run IDs privately with `.venv/bin/agent-studio runs --change "$GITHUB_SHA"`. Back up the workspace.
3. On the isolated upgrade and again after restart, repeat both checks with their original workflow IDs and matching approvals. Verify the same exit codes, counts and four run IDs. Switching workflow 109 to `demo` must exit 2 without a report or new runs.

This checks receipt recovery in one workspace. A protected GitHub environment needs its own approval test.

## Reuse a check across runners

Use this optional setup when a retry can land on another trusted runner. Each runner needs a reviewed local Studio service, the same approval, the `team` extra and access to the same PostgreSQL database. A fresh run ID still permits a new launch. Keep one suite and target pairing per workflow run. Never give these credentials to a contributor checkout.

1. Try the [disposable team lab](/agent-studio/reference/passkeys/#try-it-without-a-personal-passkey). It checks two isolated workspaces, concurrent claims, a changed target, withheld counts and revoked access. It simulates the Actions environment locally.
2. For your own setup, start with [migration 001 and an organization](/agent-studio/reference/team-access/#try-a-grant). Have a database administrator create a dedicated unprivileged login per repository. The schema owner applies migration 011 once and registers the numeric repository ID. Substitute the login, organization and ID for your installation.

```sql
\set ON_ERROR_STOP on
\set runner studio_actions
\i team/011_github_receipts.sql
INSERT INTO studio.github_policies (repository_id, org, login, enabled)
  VALUES ('123456','clinic','studio_actions',true);
```

For each additional repository, use a different login. Grant it `USAGE ON SCHEMA studio` and `EXECUTE ON FUNCTION studio.claim_github_check, studio.finish_github_check`. Insert a policy for that repository and login without reapplying the migration.

3. Put only that runner login in a private [PostgreSQL service file](https://www.postgresql.org/docs/current/libpq-pgservice.html) under `[agent-studio-actions]`. Set `PGSERVICEFILE` to the file’s path. Use a private socket or authenticated TLS with `sslmode=verify-full` and the correct CA. Keep credentials out of repositories and logs.
4. Add `"organization": "clinic"` to the protected approval from the previous section. Keep it present on **every** attempt. Use the same `github-check` command. The first runner reserves the check before dispatch. A retry after completion returns the original exit code without dispatching. A changed commit, revision, target or gate policy for the same key, unknown scopes, pending checks and database failures exit 2 without a report. There is no fallback to a local launch when shared access fails.

Only omitting the organization field selects local mode. A null or empty value is invalid. The `report` preference may change on retry. The organization defaults to status only. To allow counts, the owner sets `publish_counts=true` for the exact policy row and the approval requests `"report": "counts"`. A retry can return counts only if they were saved on completion and both settings still permit publication. Setting `enabled=false` blocks new reservations, reads and completion writes. It cannot stop a running call.

**Recover a lost response.** Retry the same workflow after the original runner finishes. If no result was committed, check the original workspace and provider logs before approving any new workflow. Reservations never expire automatically. An interrupted check may have made billable calls. Preserve receipt rows and backups. Removing a row, changing to a different database, dropping the organization from the approval or restoring an earlier snapshot can permit duplicate runs.

### Check a fresh runner locally

Use a disposable database and the sample policy above. On a private test network, start two separate encrypted example workspaces with identical definitions. Use only the local demo targets. In each client’s private terminal, set `STUDIO_GITHUB_APPROVAL` to the sample JSON with `"organization": "clinic"` added. Configure the runner service file on each client.

Apply this fictional context only to the local command. Change the run ID and attempt number for the later steps.

```sh
env GITHUB_ACTIONS=true GITHUB_SERVER_URL=https://github.com \
  GITHUB_REPOSITORY_ID=123456 GITHUB_SHA=0123456789abcdef0123456789abcdef01234567 \
  GITHUB_RUN_ID=1 GITHUB_RUN_ATTEMPT=1 .venv/bin/agent-studio github-check
```

1. Run the command from the first client. With the default organization policy and `demo-fixed`, expect exit 0 and no printed counts. Confirm two booking runs on the first server.
2. Stop that server. Retry from the second client with the same run ID and an increased `GITHUB_RUN_ATTEMPT`. Expect the same exit code and no new runs on the second server.
3. Restart the first server. With a new run ID, try both clients at the same time. Only one server should receive a launch. A client arriving while the decision is pending exits 2. Retry it after the first finishes.

This exercise passed with local Linux containers, the example suite, a PostgreSQL 19.0 server and verified TLS. A blocked launch also returned the original counts on a fresh runner when allowed. Disabling count publication hid those counts on the next retry. The exercise does not validate GitHub’s protected environment.

A separate local test stopped the client just after reservation, just before saving the result and just after the database committed it. In the first two cases a fresh runner exited 2 even though only one suite had started. A pending reservation alone cannot tell you whether a call happened. In the third case the fresh runner returned the saved block decision. None of the retries dispatched a suite.

### Restore approval receipts before reconnecting runners

A backup can predate a run or a change in sharing permissions. Keep runners disconnected during recovery. When possible, let active clients finish first. Disabling a repository also blocks a running client from saving its result.

1. Have the database owner check the restored `studio.github_policies` row against the current repository ID, organization, runner login and sharing policy. Keep any unverified repository disabled.
2. Have the owner compare `studio.github_receipts` privately with a trusted copy taken after the last activity. Check the retry keys, approval fingerprints, pending reservations and saved decisions. Matching totals alone can hide a missing receipt. Keep tickets, fingerprints and retry keys out of logs. If any receipt is missing or unverified, keep the runner disconnected and recover the history from an authoritative backup. Retrying against the incomplete copy could start another suite.
3. In a disposable rehearsal, restore the saved receipts for a pass, a block and a pending reservation. With the test repository enabled for status only, [retry each workflow locally](#check-a-fresh-runner-locally) from a fresh workspace with the approved test definitions and gate policy but no run history. Keep the original workflow run ID and approval for each retry. Expect the two saved exit codes, exit 2 for the pending reservation, no counts and zero new runs. Confirm the intended policy before reconnecting.

An older local backup contained six of seven receipts and still allowed counts. Disabling the repository on that copy blocked retries. A later backup matched all seven receipts and restored both `enabled=false` and `publish_counts=false`. A retry still failed. On the verified test copy, the owner set `enabled=true` and left `publish_counts=false`. The runner then returned the saved pass and block without counts, refused both pending reservations and launched no tests.

In a separate test, turning off counts just before the save preserved the decision without counts. Re-enabling counts later could not publish them.

## Exchange a redacted trace file

Open a finished run and select an attempt. Choose **Preview trace export**, inspect the included event types and select **Download redacted trace**. The JSON file contains a standalone trace ID, event kinds, turn numbers and parent links. It omits transcripts, audio, tool names and values, target details, change references and workspace run IDs.

To inspect an existing version 1 JSON trace, choose **Import trace file** in the workspace navigation. Select the file, choose **Preview trace** and review the event types and lineage. Choose **Import trace** to save it in this workspace. An identical file returns the existing record. Preview and import issue no target requests. Files larger than 64 KiB and traces with more than 502 events are rejected, along with unsupported versions and unknown fields.

The local REST interface exports through `GET /api/runs/{id}/trace-files/{attempt}`. Send the JSON file to `POST /api/trace-files/preview` and use the returned revision with `PUT /api/trace-files?revision=…` for explicit import. Retrieve a stored file at `GET /api/trace-files/{id}`. The pilot keeps imports outside run history and uses local workspace access. For team jobs, [share one redacted worker trace](/agent-studio/reference/team-jobs/#share-a-redacted-trace) with an explicit preview and the summary’s access and expiry limits.

To [cite an imported event in a new dataset case](/agent-studio/guides/write-a-test/#cite-an-imported-trace-event), use the stored file’s `trace`, preview `revision` and one complete `event` from its `events` list as the row’s `source`. Send `rows` of `case` and `source` pairs with the previous dataset revision in `previous` (empty for a new dataset) to `POST /api/datasets/{name}/curation/preview`. Check the additions and errors before sending the same body plus the returned `preview` to `POST /api/datasets/{name}/curation`. The preview binds the citations too. Use `GET /api/datasets/{name}/sources?revision=…&traces=true` to include trace citations in a private source lookup. The default lookup returns only graded run references.
