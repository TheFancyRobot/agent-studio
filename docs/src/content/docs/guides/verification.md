---
title: Gate a change in CI
description: Check the original results of a single suite and report counts without copying its evidence to GitHub.
sidebar:
  order: 6
---

Use a gate when a decision needs to cover exactly one launch. A [change reference](/agent-studio/guides/changes/) can group many experiments. The gate uses only the runs created together by one request, even if another run has the same reference.

For scenario-level differences between two requests, [compare launches](/agent-studio/guides/regressions/).

## Try a passing and a failing gate

[Start the demo workspace](/agent-studio/guides/quickstart/). Use a second terminal from the repository root.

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

Open any run in the suite and choose **Check merge gate** in Evaluation. Refresh while members are pending. Use `agent-studio verification RUN_ID`, MCP `verification` with `id`, or `GET /api/runs/{id}/verification` for the same snapshot. Look at `decision` and `pending` when polling. The read command exits successfully when the request succeeds, including for a blocked decision.

| Condition | Decision | Final exit from `--gate` |
| --- | --- | --- |
| Any verified failure, including one with an execution error | block | 1 |
| Other runs still active and no failure | pending | Keep waiting |
| No failure, with incomplete evidence | block by default, or warn | 2 for block, 0 for warn |
| Every run completed and passed | pass | 0 |

Inconclusive or unjudged evaluations, interrupted grading and unsuccessful execution count as incomplete unless the run failed a required evaluation. A failed connection to Studio or a rejected launch exits 2 regardless of policy. Inspect local service logs for details. The existing `--wait` still prints full results and uses strict exit codes.

Each member keeps its original outcome. Rejudging changes the latest evaluation in history without rewriting the gate. Launch the suite again to verify new criteria. Older runs without launch membership have no gate and remain available for inspection.

## Preview and publish a launch report

Open a finished run and choose **Preview report** in Evaluation. Wait for every member of the launch to finish, even if a failure has already blocked the gate. The built-in preview shows the original decision, policy and four counts as JSON. Rejudging or adding a triage note leaves this report unchanged.

By default there is no delivery option. A server operator can [enable a reporter or integration](/agent-studio/reference/plugins/#render-and-deliver-launch-reports). Review the exact text, the integration name and version, and the destination configured by the operator. A custom reporter can change or omit counts. Compare the reporter text with the original decision and counts above it. In the API, compare `text` against `gate`. Only the report text and request ID go to the integration.

- Close the preview to leave without sending. Choose **Publish report** only when you intend to share this text. An acknowledgement means the integration accepted the request. Check the destination to verify delivery.
- If the preview expired, reopen it and check the text again. If a request timed out or the connection was lost, check for the request ID at the destination **before** trying again. Studio never retries automatically.

From a terminal run `.venv/bin/agent-studio preview_report RUN_ID`. When an integration is enabled the response includes a request ID and single-use token. To send a reviewed report use `.venv/bin/agent-studio publish_report RUN_ID TOKEN` with the same run ID. Keep the token private and out of CI logs. It expires after five minutes, on server restart, or when displaced by 100 newer previews. See the [automation reference](/agent-studio/guides/automation/#rest-reference) for REST and MCP.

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
