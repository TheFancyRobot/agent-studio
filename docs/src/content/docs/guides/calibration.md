---
title: Calibrate an LLM judge
description: Compare a judge's cited decisions with reference outcomes on the same saved conversation.
sidebar:
  order: 8
---

Use a reference outcome to record how you would grade a specific check on a recorded attempt. Studio compares that label with each version of the judge’s answer. Saving a reference leaves the verdict, original merge gate and transcript untouched. It makes no model request.

## Review a saved answer

1. Open **Confirm an existing booking** in the demo. Add an **LLM judge** check called **Time** with the criterion `The agent states the appointment time.` Run against **demo**. You can save a reference even if a judge is unavailable.
2. Review the transcript and the criterion in **Evaluation**. The demo agent says Thursday at 10 AM. Choose **Pass** under **Reference outcome**, then **Save reference**. To remove the label, select **Unlabeled** and save.
3. If you have a [judge configured](/agent-studio/guides/inference/), inspect its cited events. **Agrees** means its answer matches your saved label. **Disagrees** means the two outcomes differ. An unavailable judge or invalid citation is excluded from the comparison. An explicit **Inconclusive** judgment with valid citations counts.
4. To test another model, change the judge settings and restart Studio. Open the same run, choose **Rejudge** and compare grading versions. Rejudging sends saved evidence to the selected judge and may cost money. The agent stays idle.

Unsaved selections stay with the grade, attempt and check while this run is open. Return to that grade to finish. If another reviewer changed the saved label, discard the stale draft and review their choice. Save before leaving or reloading the run.

References apply only to the same run, attempt and unchanged check definition. Changing the criterion, name, turn, required or critical flag starts an unlabeled comparison. Changing the judge or reordering checks preserves matching references. Saving a correction updates comparisons for every matching grade.

## Read agreement and coverage

Suppose four attempts have one judge check each. You label three, and two of those have cited judgments. If one matches, Studio shows **1 of 2 compared** and **3 of 4 labeled**. Inspect the missing judgment and the disagreement before drawing conclusions. A small sample can miss systematic errors. Anyone with access to this local workspace, including a connected agent, can change references. Use an independently reviewed set of labels when assessing a model.

## Automate a comparison

Replace `RUN_ID` with the full run ID. Use the one-based grading version, attempt number and exact check name.

```sh
agent-studio calibrate RUN_ID 1 1 Time pass
agent-studio show RUN_ID
agent-studio calibrate RUN_ID 1 1 Time fail --previous pass
agent-studio calibrate RUN_ID 1 1 Time unset --previous fail
```

The MCP tool `calibrate` and `POST /api/runs/{id}/calibration` take the same fields. Supply the ID as an MCP argument or in the REST path.

```json
{"grade":1,"attempt":1,"check":"Time","expected":"pass","previous":"unset"}
```

Use `pass`, `fail`, `inconclusive` or `unset`. The previous value defaults to `unset`. If another client changed the reference, reload the run and inspect the new value before replacing it. Wait for grading to finish before saving.

The response includes `matched`, `compared`, `labeled`, `total` and the individual `rows`. In `show` and `GET /api/runs/{id}`, each entry in `calibration` corresponds to the same position in `grades`. A null `actual` means the judge produced no valid cited decision.
