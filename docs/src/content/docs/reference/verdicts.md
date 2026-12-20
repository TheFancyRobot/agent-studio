---
title: Verdicts and incomplete calls
description: Distinguish a failed expectation, missing evidence and an interrupted call.
---

Execution describes how the session ended. The verdict describes the evidence for required checks.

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
| All checks passed before the connection dropped | Error | Pass |

In the last case the run is still incomplete. Inspect execution before treating a passing judgment as a successful verification.

[Try the scheduling example](/agent-studio/guides/write-a-test/).
