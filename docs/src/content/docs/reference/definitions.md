---
title: Project file and checks
description: Define scenarios, simulations, repeated trials and suites in studio.yaml.
---

The **Edit** form rewrites the project in normalized YAML. It removes comments. Use **Project YAML** to preserve hand-written formatting. Only the active editor is saved. A revision mismatch means someone changed the file after the editor opened. Copy your draft, close the editor, reload and reapply it to the new version.

## Minimal project

```yaml
version: 1
project: Calendar
suites:
  smoke: [move]
scenarios:
  - id: move
    name: Move a booking
    target: demo-fixed
    repeats: 3
    threshold: 0.66
    turns:
      - Please move my appointment.
      - Friday morning, please.
    checks:
      - name: Save Friday
        kind: argument
        tool: reschedule
        field: day
        expect: Friday
        critical: true
      - name: Confirm Friday
        kind: contains
        turn: 2
        expect: Friday
      - name: Reply quickly
        kind: latency
        expect: "2000"
        required: false
```

Expect three passes. Using **demo** instead should fail the critical check. Change `target` to an enabled ID from `agent-studio project`. Avoid putting secrets or private recordings in definitions. The parser rejects unknown keys, aliases and duplicate keys.

## Scenario settings

Use unique, stable IDs of up to 80 letters, digits, hyphens, periods or underscores beginning with a letter or digit. Suite names and scenario IDs share a namespace. A suite lists scenario IDs, each once. Use **Project YAML** for suites.

- **turns** holds 1–50 caller messages. Interactive mode replaces these with typed turns.
- **persona** optionally gives instructions to a [caller model](/agent-studio/guides/connect/). Studio plays the scripted opening, then asks the caller for each next message until it returns `[END]` or reaches **max_turns** (default 6, maximum 50 including the opening). The model can end early. A long opening can consume the budget.
- **repeats** starts 1–20 independent attempts. **threshold** is the minimum passing fraction in (0, 1]. Studio rounds the required count up. Two passes satisfy 0.66 across three attempts. A critical failure always fails the set. Missing critical evidence leaves it inconclusive unless a verified failure already decides it.
- **checks** is a list of up to 50 uniquely named rules. An empty list is unjudged. **turn** is one-based and optional. **required** defaults to true. An optional check cannot be critical.

## Evidence rules

Quote numeric or boolean expectations. Every rule takes a string in `expect`.

| Kind | Evaluation |
| --- | --- |
| contains | At least one scoped agent reply contains the text, ignoring case |
| tool | The named tool was called. Use the tool name for both tool and expect |
| argument | Check the exact top-level field of all observed calls to tool |
| result | Check a top-level field in recorded results for tool |
| latency | Maximum time in milliseconds from sending the turn to receiving a reply event, including synthesis when used |
| judge | The judge reads expect as a rubric and returns a verdict, reason and event references |

A missing tool call can fail a complete run only if the adapter declares complete tool visibility. Otherwise the observation is inconclusive. A mismatched observed argument is a failure even when another argument is unavailable. See [verdicts](/agent-studio/reference/verdicts/).

## Compare historical results

Each grading version shows the threshold used for that version. Cancelling a rejudge leaves the earlier grades and pins intact. **Grading interrupted** in Recent runs means no new grade was saved. Open the run for details and select **Rejudge** to retry.

A run preserves its scenario snapshot and source revision. **Rejudge** applies the latest checks and threshold with the current judge to the same recorded attempts. Keep scenario IDs stable. Select a grading version to inspect its original citations. A pin preserves the selected grading version even after rejudging. Choose a different version and pin it to change the baseline. The suggested baseline is a recent completed passing run with the same scenario ID. Check the target and grading policy before drawing conclusions. A changed definition, endpoint or model alias can alter comparability.
