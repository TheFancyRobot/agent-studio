---
title: Verify a change
description: Find the runs behind an issue, check coverage and compare evidence across targets.
sidebar:
  order: 5
---

A change reference groups related runs in this workspace. Use a stable label such as `fix-17` or a full commit ID. Use different labels for separate revisions if you need to tell them apart. References are visible in history and request URLs. Keep credentials and customer details out of them.

## Check a fix

1. [Start a workspace](/agent-studio/guides/quickstart/). Select **Reschedule an appointment**, enter `fix-17` in **Change reference** and run against **demo**.
2. Pin the failing run. Select **Run again**, keep the same reference and choose **demo-fixed**. Run the test.
3. Open **Changes** in the sidebar. Search for `fix-17`. In a fresh workspace, expect two judged runs, one failed and one passed. The failure remains visible after the fix.
4. Select the reference to see its exact runs. Open the passing run and choose **Compare with pinned run** to inspect the changed tool arguments. Opening a specific run turns off **Follow**.

A suite applies its reference to each scenario run. Each run counts once, even with repeated attempts or multiple grading versions. Search is case-sensitive and literal. It can find both `fix-17` and `fix-170`. Selecting a row matches only that reference, ignoring surrounding whitespace. Use **Untagged runs** to inspect missing or whitespace-only references.

To find regressions between two suites with the same selection, [compare their original launches](/agent-studio/guides/regressions/).

## Open a GitHub reference

Use a full GitHub.com issue, pull request or commit URL as the reference. For example, `https://github.com/example/booking/pull/17` becomes a link when you open the run. You can also enter `example/booking#17` for an issue number. Use a full 40- or 64-character commit ID in a commit URL. Leave out query parameters and fragments.

Studio recognizes these formats locally. It makes no API request and does not verify that the destination exists. Opening a link visits GitHub in a new tab. CLI and MCP `show` and the run API return the destination in `github_url`. The original label remains the grouping key. Bare numbers and other hosts remain plain text.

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

Both lists return up to 100 entries, newest first. Use **Next** or increment `offset` by 100 until you receive fewer than 100. If new runs start while paging, refresh from the first page. Use the returned run ID with `show` to read its evidence.
