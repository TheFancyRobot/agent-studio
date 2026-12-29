---
title: Verify a change
description: Find the runs behind an issue, check coverage and compare evidence across targets.
sidebar:
  order: 5
---

A change reference groups related runs in this workspace. Use a stable label such as `fix-17` or a full commit ID. Use different labels for separate revisions if you need to tell them apart. References are visible in history and request URLs. Keep credentials and customer details out of them.

## Check a fix

1. [Add the examples](/agent-studio/guides/quickstart/#try-the-examples) if needed. Select **Reschedule an appointment**, enter `fix-17` in **Change reference** and run against **demo**.
2. Open **Triage, reports and baseline** and pin the failing run. Select **Set up rerun**, keep the same reference and choose **demo-fixed**. Run the test.
3. Open **Changes** in the sidebar. Search for `fix-17`. In a fresh workspace, expect two judged runs, one failed and one passed. The failure remains visible after the fix.
4. Select the reference to see its exact runs. Open the passing run, then **Triage, reports and baseline**, and choose **Compare with pinned run** to inspect the changed tool arguments. Opening a specific run turns off **Follow**.

Open a count such as **1 failed** to see just those runs. After opening a run, use **Back to Changes** or browser Back. Studio restores the search, page, filter and focused row in the same tab. If a run moved or no longer matches, adjust the filter or search again. **Back to All runs** works the same way in run history. This search context stays in memory and is lost on reload.

A suite applies its reference to each scenario run. Each run counts once, even with repeated attempts or multiple grading versions. Search is case-sensitive and literal. It can find both `fix-17` and `fix-170`. Selecting a row matches only that reference, ignoring surrounding whitespace. Use **Untagged runs** to inspect missing or whitespace-only references.

To find regressions between two suites with the same selection, [compare their original launches](/agent-studio/guides/regressions/).

## Record the agent version

Keep the same change reference while comparing two builds. In **Test setup** or **Run suite**, expand **Agent version (optional)**. Fill in the details you know. Leave uncertain fields blank.

| Field | What to record |
| --- | --- |
| Git commit | Full 40 or 64 character hexadecimal ID of the agent source. |
| Local edits | Choose **Clean** for an unchanged checkout or **Modified** if local changes contributed to the test. Leave **Unknown** for an unverified build. |
| Deployment label | A release or environment identifier such as `staging-42`. Start with an ASCII letter or digit and use up to 80 letters, digits, dots, underscores or hyphens. |

Run the test. Look for **Reported version** beside the run details. Changing the target or its integration settings clears the fields. **Set up rerun** starts with blank version fields so you can describe the new build. A suite applies one set of values to every member. Leave the deployment blank if it differs across members. If another client changes the project or its integrations while the suite dialog is open, reopen it to check the current targets and enter the version again.

From the agent repository, first check `git status --short`. If there is no output and you know the deployment came from that commit, for example, run

```sh
agent-studio run booking --change fix-17 --commit "$(git rev-parse HEAD)" --edits clean --deployment staging-42
```

MCP `run` and REST `POST /api/runs` accept optional `commit`, `edits` (`clean` or `modified`) and `deployment` strings. Omit unknown values. Reusing a request key requires matching details. Read `provenance` in `show` or the launch comparison. Older runs may omit this field.

For a [Retell web call](/agent-studio/guides/retell/), enter `retell-v2` if you expect agent version 2. Use the decimal version number without leading zeros, including `retell-v0` for version zero. Studio requests the active version and reads the resulting call record.

For a [Vapi web call](/agent-studio/guides/vapi/#check-the-call-version), enter `vapi-assistant-v2` or `vapi-squad-v2` for version 2 of the corresponding target. Use the label for the selected target only. A squad version does not identify an individual member’s version.

The label never selects a version or prevents a call. Check **Provider version** on each attempt. Studio compares numbered labels only for the same provider and target type. **Differs from reported deployment** means the call ran a different version than expected. A Vapi assistant label on a squad call or a custom label such as `staging-42` leaves the comparison blank.

The provider number identifies the agent or squad version at call setup. It cannot establish which commit was deployed or whether an editable version changed. The project revision still identifies the test definition. Version labels do not affect verdicts or authorize a merge. Keep secrets and customer identifiers out of these fields. They appear in plain text in downloaded comparisons.

### Check two local builds

For a single-file agent you control, you can check which source you launched. Keep the test project and target URL fixed.

1. In a clean, trusted checkout of the agent, record the full commit ID. Compare `git hash-object --no-filters booking.py` with `git rev-parse HEAD:booking.py`. Use the file’s path from the repository root in both commands. Check its dependencies and configuration separately.
2. Start the reviewed file locally. Run the same scenario for each build, restarting the agent after the change. Use a fresh request key and record the commit and local edits for each launch.
3. Run `agent-studio regressions AFTER_ID --baseline BEFORE_ID` with the two run IDs. Match each `provenance.commit` to your records and check the cited tool arguments in the original runs.

A local check served the [Pipecat booking example](/agent-studio/guides/local-verification/) and a one-line fix from two clean Git commits at the same URL. Event 4 requested Thursday before the fix and Friday afterward. The comparison showed **Recovered**. Reusing the second launch’s key with a different commit failed. Restarting Studio and rejudging with the agent offline preserved both original outcomes and commit IDs. A remote deployment needs its own evidence linking the running build to source.

### Check a deployed file against a commit

For a single-file deployment, get the full commit ID from the reviewed release and a read-only copy of the file used by the running process. Run both commands in a trusted checkout that contains the commit. Replace the example commit, repository path and deployed copy with your own.

```sh
commit=ce18e76b6eeb0d9bbe5f5c8e90ebbd125e817b682be8d9a1312c13c601a13f20
git rev-parse --verify "${commit}:examples/pipecat/booking.py"
git hash-object --no-filters /path/to/deployed/booking.py
```

Both commands must succeed and print the same **file** ID. Record the **commit** ID in Studio. If the file differs, investigate before marking the checkout clean. Check the running image, launch command, dependencies and configuration separately. A matching source file alone cannot establish which process answered the request.

In a local test, Studio on macOS ran the same [pickup test](/agent-studio/guides/vapi-pizza/#compare-a-ticket-lookup-with-pipecat) against two successive Linux deployments. We compared the file in each container with its GitHub revision. The [earlier build](https://github.com/TheFancyRobot/agent-studio/blob/ab9797b7f62140d3d9e3a663b4b24d15c17a6539245e79532ab48218b29a5146/examples/pipecat/booking.py) lacked `/tickets`. The [later build](https://github.com/TheFancyRobot/agent-studio/blob/ce18e76b6eeb0d9bbe5f5c8e90ebbd125e817b682be8d9a1312c13c601a13f20/examples/pipecat/booking.py) looked up ticket 417 at event 2 and answered at event 4.

The same comparison also ran on three Ubuntu virtual machines on one Mac. Studio connected to the two agents over secure WebSockets. Each agent received one request, including retries with the same launch key. The files on both hosts still matched their Git revisions after the test. The CLI, REST and MCP results agreed after restart and rejudging.

The comparison showed **Incomplete** and **0 of 1 comparable**. The first launch produced no answer to grade. A later pass needs a conclusive earlier failure to count as a recovery. In the [exported comparison](/agent-studio/guides/regressions/#automate-a-comparison), match each full `provenance.commit` and deployment label against the release records before drawing conclusions. Keep the file private.

## Triage a run

Open a finished run, then open **Triage, reports and baseline** below the checks and find **Run triage**. Select the latest grading version, then **Add triage note**. Enter a team or owner label, choose a disposition and record the evidence behind your decision. For example, “Event 5 saved Thursday after the caller asked for Friday.” Choose **Save note**. Find the run again by searching for the owner or disposition in **Search workspace**. This search covers the 100 most recent runs. Choose **Search all runs** to find older matches by the latest owner or disposition. The search excludes note text.

| Disposition | Use it when |
| --- | --- |
| Investigating | Someone needs to check the evidence. |
| Confirmed | You verified a problem. |
| Expected | The observed behavior was intentional. |
| Resolved | A follow-up addressed the problem. Record the new run ID in the note. |

Every save adds a dated entry. **Triage notes** shows the newest first, including the submitting interface and grading version. Clear the owner to unassign. Disposition applies to the run across grades. Marking a failure resolved leaves the original verdict and merge gate intact. To change a manual decision, [review the check](/agent-studio/reference/verdicts/#review-a-manual-check).

If another client adds a note or grade, review it before saving. **Use latest values** reloads the owner and disposition while retaining your unsaved note. Navigating away discards a draft.

Owners are labels. Studio sends no notification and verifies no identity. Anyone with access to the local service can read and add notes. Notes stay in the run record, including in full snapshots and local backups. Run lists expose the latest owner and disposition. Keep secrets and customer details out of all three fields.

### Record triage through automation

Use `agent-studio show RUN_ID` to read the current run. Set `revision` to the number of `triage` entries (zero when absent) and `grade` to the number of `grades` (zero if grading never finished). The following example assumes no notes and one grade.

```sh
agent-studio triage RUN_ID 0 1 confirmed "The agent saved Thursday instead of Friday." --owner "Booking team"
```

MCP exposes `triage` with `id` and the fields below. For REST, send this body to `POST /api/runs/{id}/triage`.

```json
{"revision":0,"grade":1,"disposition":"confirmed","note":"The agent saved Thursday instead of Friday.","owner":"Booking team"}
```

Supply the owner on every update. Omitting it clears the assignment. The owner allows 80 characters and the required note allows 8,000. The response gives the next `revision`. On a conflict, read the run again and reconcile the newer decision before retrying.

## Open a GitHub reference

Use a full GitHub.com issue, pull request or commit URL as the reference. For example, `https://github.com/example/booking/pull/17` becomes a link when you open the run. You can also enter `example/booking#17` for an issue number. Use a full 40- or 64-character commit ID in a commit URL. Leave out query parameters and fragments.

Studio recognizes these formats locally. It makes no API request and does not verify that the destination exists. Opening a link visits GitHub in a new tab. CLI and MCP `show` and the run API return the destination in `github_url`. The original label remains the grouping key. Bare numbers and other hosts remain plain text.

## Open the runs behind a count

Open **Changes** and choose a nonzero count such as **2 failed**. Studio shows only runs matching that change and outcome. Select a run to inspect its transcript, check citations and triage notes. Use **Run filter** to switch to other outcomes or **All runs** to include unfinished and unjudged sessions. Selecting the change name opens all runs for that reference. **All changes** returns to your search.

For automation, use `agent-studio runs --change fix-17 --metric fail`, call MCP `runs` with `change` and `metric`, or request `GET /api/runs?change=fix-17&metric=fail`. Omit the change to filter the workspace. Choose one metric per request.

| Metric | Runs included |
| --- | --- |
| `pass`, `fail`, `inconclusive` | Current verdict after grading finishes. Excludes active runs and interrupted grading. |
| `error`, `cancelled` | Execution outcome, regardless of grading. |

The filter applies before pagination. Each result includes the latest owner and disposition when assigned. Open the run to read its notes. The counts and drill-down load separately. A new run or rejudge between requests can change the totals.

## Read the counts

The header covers the whole workspace, even during search. The percentage is the share of saved runs with a reference, rounded down. It does not measure test completeness. Client counts identify the launching interface (`web`, `cli`, `api` or `mcp`), not authenticated people.

Each row shows the latest start time, clients, distinct targets and scenario IDs. Judged runs have a current pass, fail or inconclusive verdict. In-progress, unjudged and interrupted grading results stay in the denominator. Execution errors and cancellations appear separately. A failed check can count alongside an execution error. See [verdicts](/agent-studio/reference/verdicts/) for the decision rules.

Use **Refresh results** to pick up a completed run or a rejudge. The list is a snapshot. Review all relevant results before deciding to release a change. A reference alone does not verify a Git revision or publish anything to GitHub. Use a [merge gate](/agent-studio/guides/verification/) for one specific launch.

## Look up older evidence

With the [local service running](/agent-studio/guides/automation/), try these commands.

```sh
.venv/bin/agent-studio changes --search fix
.venv/bin/agent-studio runs --change 'fix-17'
.venv/bin/agent-studio runs --change ''
```

MCP exposes the same `changes` and `runs` arguments. REST uses `GET /api/changes?search=fix` and `GET /api/runs?change=fix-17`. Omit `change` for all runs. Send an empty value for untagged runs. URL-encode special characters such as `#` as `%23`.

The totals in `changes` include the whole workspace even when a search or an offset leaves no matching rows. For example, search for a reference you have never used. Expect an empty `items` list and the same overall run, tag and actor counts.

Both lists return up to 100 entries, newest first. Use **Next** or increment `offset` by 100 until you receive fewer than 100. If new runs start while paging, refresh from the first page. Use the returned run ID with `show` to read its evidence.


## Record an optional human review

Open a change reference in **Changes** and expand **Human review**. You can record **Pass**, **Needs work** or **Inconclusive**. Add an optional reviewer label, a short note and up to ten evidence run IDs from that change. The reviewer label is supplied by the person recording the outcome. Choose **Clear current outcome** to remove the current label. The previous decisions stay in local review history. A review can record work done outside Studio without a run link.

Expand **Share review summary** to preview the exact text before copying. It includes the decision and time. Choose separately whether to include the note and whether to include the change reference, reviewer label and evidence run IDs. Run data and private transcript evidence remain in the workspace. If two clients update the same review, Studio asks the second client to load the latest outcome before applying its draft.

To hand off a review on the same trusted workstation, open **Changes** in a second browser window and select the same reference. Under **Human review**, choose **Open evidence run** to inspect the cited run. Use **Back to Changes** to return and record the next outcome. In the first window choose **Refresh results** to see it. Review history is local. Both windows have full workspace access. Each window must choose which details to copy.

For two different team accounts, [review the outcome of a shared job](/agent-studio/reference/team-jobs/#review-a-shared-result) instead. The team preview cannot open this local workspace or its review history.

Teams may skip this step. Human review outcomes are recorded separately from test verdicts, coverage counts and CI gates. Use `GET /api/change-review?change=REF` to read the current revision, then `POST /api/change-review` with `change`, `revision` and `decision` to record a local outcome. The matching CLI and MCP commands are `change_review` and `save_change_review`.

## Compare release trends

Start dataset plans with a change reference for each release. Open **Changes → Release trends** and expand a case group. Each row shows the original passed and failed attempts, the planned count, and any inconclusive attempts. **Unstable** means that the same setup recorded both a pass and a failure for that change. Use the run buttons to inspect the original result and its evidence. Rejudging preserves the trend.

Compare attempts and runs separately. **Missing** counts planned attempts that never started. **Unjudged** counts attempts with no original judgment. A cancelled run or one with an execution error can have both saved attempts and missing ones. For example, if a plan stops after one of three attempts, expect two missing attempts, even if the first one passed.

**No original grade** groups finished runs that never saved an initial grade, including jobs cancelled in the queue. Open **Latest for run** to inspect the available history. Rejudging later leaves the original counts intact.

**Reply time** includes one sample per agent reply that has a saved duration. Studio measures milliseconds from starting the caller turn on the target to receiving that reply, including any wait for tools. Several replies to one turn each use that turn’s start. For a [configured voice agent](/agent-studio/guides/write-a-test/#test-a-configured-agent-with-saved-cases), this includes speech processing. Keep the target and speech profiles consistent when comparing timings.

Read the sample count first. For example, **3 of 4 measured** means one reply has no usable timing. Studio keeps a recorded zero and omits missing durations. It sorts the measurements and takes the first value at or above each percentile rank. For 10, 20 and 60 milliseconds, p50 is 20 and p95 is 60. With few replies, p95 often equals the slowest one. Open the run to inspect individual timings. These figures leave the verdict and [voice timing stages](/agent-studio/guides/connect/#inspect-observed-voice-timing) unchanged.

Groups have the same case revision, scenario template, target, saved environment and evaluation definition. A changed criterion or case revision appears in a separate group. Compare the counts when attempt totals differ. The view covers the latest 200 finished dataset runs with change references, including cancellations. It leaves the automated gate and any human release decision independent.

## Open the optional review inbox

Open **Changes → Review inbox** to find runs explicitly marked **Investigating** or **Confirmed** through Run triage. Search by owner, change reference or scenario. Open the run for its original evidence and triage notes, then use **Back to Review inbox** to return to the result. Updating the disposition to **Resolved** or **Expected** removes it from the inbox and preserves the notes in the run.

Use the inbox only if it fits your process. Studio leaves untriaged runs in ordinary history and does not create review items automatically. The inbox uses local workspace access. Team evidence access and retention checks are separate milestones.
