---
title: Compare launches
description: Find a regression across two suite launches, check what changed and open the evidence for either result.
sidebar:
  order: 7
---

Use this report to answer “Which scenarios started failing?” Studio reads saved runs locally. Opening a comparison makes no calls to your agent, speech providers or judge.

## Reproduce a regression

[Start Studio with the example scenarios](/agent-studio/guides/quickstart/#try-the-examples). In a second terminal run the fixed implementation first, followed by the version with the booking bug.

```sh
.venv/bin/agent-studio run booking --target demo-fixed --change good --wait
.venv/bin/agent-studio run booking --target demo --change candidate --wait
```

The second command exits with a failure as intended. Open either run from **candidate** in the web app. Under **Evaluation → Triage, reports and baseline → Launch · booking**, select **Compare launches**. Expect one regression and one unchanged result.

- **reschedule** passed on `demo-fixed` and failed on `demo`. Select the current result to inspect the incorrect day in the reschedule tool call. Open the baseline to see the correct argument.
- **confirm** passed in both launches. Unchanged can also mean that both results failed.

To compare another pair, pick **Recent launches** by short ID, time, change and first target. Studio lists up to 100 other launches of the same selection. You can also paste a full baseline run ID. Choose **Compare**, then use **Copy baseline ID** or **Copy current ID** to reuse the 32-character ID. An empty baseline uses the preceding launch. **Unmatched scenarios** appear separately. A pinned comparison uses the pinned grade and the selected current grade.

A launch includes every run created by one request. The report matches members by scenario ID, regardless of order. It shows original outcomes even after [rejudging](/agent-studio/guides/calibration/). Opening a graded result selects the original grading version. When an original graded attempt is unavailable, **Open latest run** opens the run’s current view, which may include later grades. The comparison still shows the original outcome.

## Export a comparison

Check the two launch IDs, then select **Export JSON**. The download contains the displayed comparison. If you edited the baseline or a run just finished, select **Compare** first. The sample above should show **1 regressed · 0 recovered · 2 of 2 comparable**.

Coverage counts scenarios with directly comparable results (regressed, recovered or unchanged) against all distinct IDs in either launch. If you see **0 of 2 comparable**, inspect the row labels before drawing conclusions. Both scenarios might have changed setup, for example.

**Mixed** means the original attempts had different verdicts. A scenario with one pass and one failure may still pass at a 50% threshold. A failed critical check always takes precedence. Open a result to inspect individual checks. Missing attempts were never graded. If Studio cannot establish which grade was original, the report says **Original grades unavailable**. This includes older incomplete runs, even after rejudging.

**Project** shows the first eight characters of the saved project revision. An edit in a [mapped Studio file](/agent-studio/guides/workspaces/#edit-studio-definitions) or `studio.yaml` can change it, including a comment. Look under **Reported version** for the [agent commit, local edits and deployment label](/agent-studio/guides/changes/#record-the-agent-version) supplied at launch. Open the run for the full commit. These labels cannot prove what code was deployed.

For [Vapi](/agent-studio/guides/vapi/#check-the-call-version) and [Retell](/agent-studio/guides/retell/#check-the-agent-version) web calls, compare the **Provider version** on each attempt. In the export, `deployment_checks` lists observations in attempt order. A `null` entry means no version was available for that attempt. The field is absent when no attempt has an observation. Each entry includes `observed` and, only for a comparable label, `matches`. This information does not change scenario matching or grades.

The file is plain JSON, even in an encrypted workspace. It contains scenario IDs, run IDs, target names, project fingerprints, reported agent versions (`provenance`) and any observed versions. Store it privately. It omits change references, provider configuration, conversation content, tool calls and recordings.

## Rejudge a saved suite

Open a run from the **candidate** launch above. In **Evaluation → Triage, reports and baseline → Launch · booking**, choose **Rejudge launch**. The preview lists the latest grade for each original member. Expect **reschedule** to show **v1 · fail** and **confirm** to show **v1 · pass** on a fresh demo.

1. Review the scenario IDs. Studio uses today's checks and pass thresholds for those IDs, even if you changed the suite list. It uses the original attempts and repetition count. Restore any missing scenario IDs first. For a single run, use **Rejudge**. Review the current providers in the confirmation. These may differ from the historical grade. Automation can pass the current project’s `rejudge_revision` as `revision` in the single-run REST body, MCP command or CLI `--revision` option to reject a changed project, provider or server restart. Omitting the revision accepts current settings.
2. Check the judge warning. A configured judge may receive saved messages and tool data and charge for requests. The estimate counts each judge check once per recorded attempt. Missing evidence can reduce the number of calls. Without a judge, those checks are inconclusive. Review the separate evaluator estimate if present. The selected plugin can receive saved events and tool data. REST, CLI and MCP previews include `evaluator` and `evaluator_checks`.
3. Choose **Rejudge 2 runs**. With unchanged demo checks, expect **v2 · fail** and **v2 · pass**. Select a scenario to open its latest grade. Use **Grading version** to inspect an earlier one. Studio never calls the target, caller or tools during rejudging. The original gate stays blocked.

Closing the dialog leaves accepted work running. Reopen it for the latest status. If you see **Grading interrupted**, open that member and retry with **Rejudge** to avoid charging for other members again. Earlier grades and pins remain available. Reopen the preview after a server restart, judge change or concurrent edit to the project or grades. A busy member, missing scenario or full queue prevents the entire batch from starting.

### Automate suite rejudging

Use any original member's run ID. Review the first command's output before passing its `revision` to the second command. This is a launch preview revision, separate from the project revision.

```sh
agent-studio launch_grades RUN_ID
agent-studio rejudge_launch RUN_ID PREVIEW_REVISION
agent-studio launch_grades RUN_ID
```

MCP exposes the same commands. REST uses `GET /api/runs/{id}/launch-grades` and `POST /api/runs/{id}/rejudge-launch` with `{"revision":"PREVIEW_REVISION"}`. A 202 returns the original run IDs. Read the preview again until no row is busy. Check each row's `grading_error` before using its latest verdict. A successful rejudge adds one grade to each member. These are live results and can change again after other grading requests.

## Rejudge both launches together

From the comparison, choose **Preview rejudging both launches**. Check the baseline and current IDs. Changing the baseline field hides the previous report until you apply the new value with **Compare**.

The preview includes all original members on both sides, even scenarios present in only one launch. Review the combined estimate for the judge and evaluator. Saved evidence may leave the workspace and judge calls may incur charges. For the sample, choose **Rejudge 4 runs** to use the same current checks on both sets of attempts. Select a row to inspect its latest grade. The comparison and JSON export still show the original results.

Studio checks both launches before queueing either one. It accepts up to 100 runs combined, subject to available queue capacity. Rejudge larger launches separately. If any member is missing, busy or changed, resolve the issue and reopen the preview. An interruption after acceptance can leave some grades complete. Inspect the individual rows before retrying.

```sh
agent-studio launch_grades CURRENT_RUN_ID --baseline BASELINE_RUN_ID
agent-studio rejudge_launch CURRENT_RUN_ID PREVIEW_REVISION --baseline BASELINE_RUN_ID
agent-studio launch_grades CURRENT_RUN_ID --baseline BASELINE_RUN_ID
```

MCP accepts `baseline` on both commands. For REST, add `?baseline=BASELINE_RUN_ID` to the preview and include `"baseline": "BASELINE_RUN_ID"` alongside `revision` in the submission. Each preview row identifies the first run of its launch in `launch`. A preview for one pair cannot authorize a different pair or a single launch.

## Choose a baseline

Leave **Baseline run ID** blank for the preceding launch of the same scenario or suite in workspace insertion order. This includes unfinished launches and ignores change labels, pins and pass rates. To compare a specific release, paste the full ID of any member of that launch from the run URL after `#`. Select **Compare**. The header abbreviates the first member ID for each launch.

The baseline must be a different launch with the same selection. If no earlier launch exists, run the selection again or supply another launch explicitly. Runs from before launch tracking remain available for individual inspection. Reusing a suite ID for an unrelated purpose can make the comparison misleading.

## Review a launch

Regressions appear first among scenarios that occur in both launches. Narrow the rows by scenario ID or result in **Show results**. **Unmatched** shows additions and removals separately from failures. Each result lists the original outcome and the number of passing attempts out of the planned attempts. The summary covers both full launches. The displayed row count reflects your filters.

When the comparison opens, focus moves to **Launch comparison summary**. With a screen reader, listen for counts for regressions, recoveries, comparable and unmatched scenarios. If you move to the baseline controls while results load, focus stays there and Studio announces just the counts when they arrive. Read the shortened baseline and current IDs on the line above the summary.

Choose **Regressed** in **Show results** and listen for the filtered count. For example, eight regressions in a comparison of 100 scenarios should give **Showing 8 of 100 scenarios**.

Open a baseline or current result to inspect its evidence. **Back to launch comparison** or browser Back restores your baseline, filters, sort and selected row in the current browser session. **Export JSON** downloads the complete comparison, including rows outside your filters.

Share a comparison by sending the exported JSON to your intended recipients. To share a report based on the original gate counts for one launch, open that run and choose **Preview report** under **Triage, reports and baseline** in Evaluation. [Publishing a launch report](/agent-studio/guides/verification/#preview-and-publish-a-launch-report) requires an integration configured by the server operator.

## Interpret the rows

| Status | What to check |
| --- | --- |
| Regressed or recovered | The original result went from passed to failed or the reverse. Inspect both targets and their evidence before assigning a cause. |
| Unchanged | Both passed or both failed. Details and individual criteria may still differ. |
| Added or removed | Only one launch includes the scenario ID. Renaming an ID has this effect too. |
| Pending or incomplete | A member is still running or lacks a conclusive outcome. Choose **Compare** again after it finishes. A verified failure still takes precedence over execution errors. |
| Interactive | At least one run used manual input. Review the actual caller turns. |
| Setup changed | The script, checks, repetition settings, mock data, tool policy, caller model, speech profile or grading policy changed. Check those differences before blaming the target. |

A different judge only affects comparison when a judge check was configured. Studio treats reordered mock data as a setup change because the evaluation engine can compare nested values as text.

Target changes are expected. Display names and the selected target do not by themselves make the setup different. Matching labels cannot establish that two deployments ran the same software or that simulated callers used identical words. A regression count of zero can include missing coverage, incomplete results and known failures. Use the [merge gate](/agent-studio/guides/verification/) for release decisions.

## Automate a comparison

```sh
.venv/bin/agent-studio regressions CURRENT_RUN_ID
.venv/bin/agent-studio regressions CURRENT_RUN_ID --baseline BASELINE_RUN_ID > comparison.json
```

MCP exposes `regressions` with `id` and optional `baseline`. REST uses `GET /api/runs/{id}/regressions?baseline=BASELINE_RUN_ID`. Omit the query for the preceding launch. The result lists `selection`, first member IDs (`current` and `baseline`) and `rows`. Check each row’s `status` and use its `before.id` or `after.id` with `show`. An absent side is null. The command exits successfully when it reads the report, including when a scenario regressed.

Read `coverage.comparable` alongside `coverage.total`. Each present member includes the full `project_revision`, the number of attempts `planned` and the original verdicts in `attempts`, in execution order. A null list means no verified original grade. An empty list means the grade covered zero attempts. The [counts-only gate](/agent-studio/guides/verification/#report-to-github-actions) remains separate.
