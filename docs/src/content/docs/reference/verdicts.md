---
title: Verdicts and incomplete calls
description: Distinguish a failed expectation, missing evidence and an interrupted call.
---

Execution describes how the session ended. The verdict describes the evidence for required checks. If **Recent runs** shows **Execution error**, open the run to see the cause and the separate verdict. For example, a [Vapi connection error](/agent-studio/guides/vapi/#diagnose-an-audio-connection-error) can leave the attempt without a reply to evaluate.

## Required checks

1. **Fail** if a required check has a verified failure, even if another lacks evidence.
2. **Inconclusive** if no required check failed and any required evidence is missing.
3. **Pass** when all required checks pass.

Optional observations do not change the verdict. A session with no evaluation is unjudged.

[Reference outcomes](/agent-studio/guides/calibration/) measure agreement with a judge. Saving one leaves the verdict and any launch gate unchanged.

## Examples

| Observation | Execution | Verdict |
| --- | --- | --- |
| Caller asks for Friday and the tool receives Thursday | Completed | Fail |
| Confirmation is audible but required tool history is unavailable | Completed | Inconclusive |
| The audio connection never opened and the test required a spoken reply | Error | Inconclusive |
| All checks passed before the connection dropped | Error | Pass |

In the last case the run is still incomplete. Inspect execution before treating a passing judgment as a successful verification.

[Try the scheduling example](/agent-studio/guides/write-a-test/).

## Review a manual check

Use a manual check when the answer requires a person to inspect saved evidence. A required manual check starts **inconclusive**. An optional one leaves the verdict alone. A verified failure still takes precedence.

1. Open **Confirm an existing booking** in a workspace with [example scenarios](/agent-studio/guides/quickstart/#try-the-examples). In **Edit**, open that check and change its rule to **Manual review**. Keep the check name **Give the date and time** and enter `Does the agent state a specific time?` in **Grading instructions**.
2. Save and run the scenario. In **Evaluation**, expand **Review manually** on the latest grading version. Read the caller and agent messages for the selected attempt.
3. Choose **Pass**, select event **#2** and enter `The agent confirms Thursday at 10 AM.` Choose **Save judgment**. Expect version 2 to pass. Select version 1 to see the original inconclusive result.
4. To correct a decision, select the latest grading version and choose **Revise judgment**. A pass or fail needs one supporting event from the selected attempt and, if specified, the check's turn. Choose **Inconclusive** and record why when evidence is insufficient. You may omit the event in this case.

Switching attempts preserves each draft’s decision, reason and event in this tab. Saving one judgment keeps the others. If another grade arrives, review the latest evidence and discard the outdated draft before starting again. Save before leaving or reloading the run.

Each decision appends a grading version using the same policy, other results and recorded attempts. It calls no agent or judge. Thresholds and critical checks still apply. Existing pins, original gate results and execution state stay unchanged. The displayed client identifies the submitting interface. It cannot verify a person's identity. Anyone with local access can submit a judgment.

**Rejudge** applies the current criteria and starts manual checks as inconclusive again. It may call a configured LLM judge. If another client already changed the grade, read the latest version before resubmitting. Retry interrupted grading before reviewing.

### Automate a judgment

Use `agent-studio manual_grade RUN_ID 1 1 "Give the date and time" pass "The agent confirms Thursday at 10 AM." --event 2` for the example above. Replace the run ID with the full ID from the URL. For REST, send the following body to `POST /api/runs/{id}/manual-grade`. MCP exposes `manual_grade` with the same fields plus `id`.

```json
{"grade":1,"attempt":1,"check":"Give the date and time","outcome":"pass","reason":"The agent confirms Thursday at 10 AM.","event":2}
```

Grades, attempts and event IDs start at one. Use `pass`, `fail` or `inconclusive`. The response includes the new grade number and overall verdict. Read the full version with `show`. Keep private details out of the reason and shell history.
