---
title: Project file and checks
description: Define scenarios, simulations, repeated trials and suites in YAML.
---

New Git projects use [separate Studio files](/agent-studio/guides/workspaces/#edit-studio-definitions). The examples below show their combined project in the editor and API. For a single `studio.yaml`, the **Edit** form rewrites normalized YAML and removes comments. Use **Project YAML** to preserve hand-written formatting in single-file mode. Only the active editor is saved. A revision mismatch means someone changed the file after the editor opened. Copy your draft, close the editor, reload and reapply it to the new version.

Use [mock tool responses](/agent-studio/guides/mocks/) to test a local agent against fixed results.

## Empty project

New local workspaces start with this definition. The default name comes from the workspace configuration or single-file project. The application header shows **Agent Studio**.

```yaml
version: 1
project: Agent tests
scenarios: []
```

Keep the `scenarios` list even when it is empty. Each suite must reference at least one existing scenario. Add a scenario before running a test or publishing a team catalog.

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

## Shared fixtures and rubrics

Use a fixture ID instead of a list in `turns` and a rubric ID instead of a list in `checks`. Here both targets receive the same question.

```yaml
version: 1
project: Compare booking agents
fixtures:
  status:
    - When is my next appointment?
rubrics:
  date:
    - name: Confirm Thursday
      kind: contains
      expect: Thursday
suites:
  compare: [current, candidate]
scenarios:
  - {id: current, name: Current, target: demo, turns: status, checks: date}
  - {id: candidate, name: Candidate, target: demo-fixed, turns: status, checks: date}
```

Each library has its own IDs using the scenario ID syntax. Fixtures contain 1–50 turns. Rubrics contain 1–50 checks with unique names. Targets, tool mocks, interruptions, repetitions and thresholds stay on each scenario. Set caller instructions inline or link a shared caller profile. Studio rejects missing names, invalid library entries and interruptions outside the resolved script. It never loads a file or URL from a reference.

The API, CLI and MCP `project` command preserve IDs in `definition`. Use [preview and save](/agent-studio/guides/write-a-test/#preview-changes-before-saving) on the whole project, then run `agent-studio run compare --wait`. Run snapshots store expanded lists so you can inspect the exact turns and checks even after someone edits or removes an entry. The [visual editor](/agent-studio/guides/write-a-test/#reuse-caller-turns-and-checks) can create, link and detach entries.

## Scenario settings

Use unique, stable IDs of up to 80 letters, digits, hyphens, periods or underscores beginning with a letter or digit. Suite names and scenario IDs share a namespace. A suite lists scenario IDs, each once. Use **Project YAML** for suites.

- **target** is the default agent ID. If the editor shows **Unavailable**, that ID is missing from this workspace. You can keep the saved ID for another workspace or select an enabled target before running here. Saved mock responses stay read-only in the form while the target is unavailable. Select a compatible target to edit them.
- **turns** holds a fixture ID or 1–50 caller messages. Interactive mode replaces these with typed turns.
- **persona** optionally gives instructions to a [caller model](/agent-studio/guides/inference/). Studio plays the scripted opening, then asks the caller for each next message until it returns `[END]` or reaches **max_turns** (default 6, maximum 50 including the opening). As a separate word at the end of a generated line, `[END]` ends the conversation after the target answers that line. Scripted text is literal. A long opening can consume the budget.
- **caller_profile** references a project-level **caller_profiles** entry. Set its **goal**, **behavior** (correction, brevity or handoff) and **max_turns** (default 6, maximum 50 including the opening). The profile's turn limit applies to linked scenarios. A scenario with a profile cannot also set **persona**. Studio saves the resolved instructions and profile revision in each run snapshot.
- **repeats** starts 1–20 independent attempts. **threshold** is the minimum passing fraction in (0, 1]. In the form, open **Advanced** and enter **Required pass rate (%)** as a percentage above 0 and up to 100. For example, entering `50.1` saves `threshold: 0.501` and requires both of two attempts to pass. Studio rounds the required count up. Two passes satisfy 0.66 across three attempts. A critical failure always fails the set. Missing critical evidence leaves it inconclusive unless a verified failure already decides it.
- **checks** is a rubric ID or a list of up to 50 uniquely named rules. An empty list is unjudged. **turn** is one-based and optional. **required** defaults to true. An optional check cannot be critical.

## Scripted interruptions

Add this scenario to `scenarios` after [connecting a speaking bot](/agent-studio/guides/connect/#test-an-interruption). Run it with `.venv/bin/agent-studio run correct-day --wait` or pass `correct-day` as the selection in REST or MCP. Look for two interruption events and a passing check when the target confirms the interruption.

```yaml
- id: correct-day
  name: Correct a date during the reply
  target: pipecat-audio
  turns:
    - Please read me the available times on Thursday.
    - Sorry, I meant Friday.
  interrupt:
    turn: 2
    after_ms: 250
  checks:
    - name: Acknowledge interruption
      kind: interruption
      turn: 2
      expect: reported
```

One optional `interrupt` applies to each attempt. Choose a scripted caller turn from 2 through the last line, within the persona turn budget if used. The integer delay ranges from 0 to 10,000 ms. Scripted interruptions require an audio target with caller synthesis. The delay you set in **Edit** starts when Studio detects agent speech. If the speaking window closes first, Studio sends the correction as a regular turn.

Choose **Agent says** on the correction turn to check the spoken answer. Add **Target reports interruption** only when you also need an acknowledgment. For example, a Pipecat bot can report an interruption. [Vapi voice](/agent-studio/guides/vapi/), [Retell voice](/agent-studio/guides/retell/) and [LiveKit](/agent-studio/guides/livekit/#interrupt-a-livekit-reply) use local audio activity and leave that check **Inconclusive**.

Interactive runs ignore the script and its timing. When you [interrupt manually](/agent-studio/guides/connect/#interrupt-a-speaking-agent), grade the same check only on targets that emit `reported`. For Vapi or Retell, inspect the local `sent` event and check the next reply separately. Set the check to the turn that sends the correction or omit `turn` to accept any confirmed interruption.

The interrupting line keeps its own turn number. The transcript records `sent` with `elapsed_ms` for an attempted overlap or `missed` for a regular send. Only an explicit target signal after the attempted overlap and before the next inference produces `reported`. The check measures acknowledgment. Verify the content of the new reply separately.

## Evidence rules

Quote numeric or boolean expectations. Every rule takes a string in `expect`. Write booleans, null and whole numbers as they appear in the transcript, such as `"true"`, `"null"` or `"3"`. Decimals, lists and objects can be displayed differently from the value compared, so check a scalar field where possible. Existing checks that use `"True"` or `"None"` still work.

| Kind | Evaluation |
| --- | --- |
| contains | At least one scoped agent reply contains the text, ignoring case |
| tool | The named tool was called. Use the tool name for both tool and expect |
| forbidden_tool | Use `expect: absent`. An observed call fails. Absence passes only if the attempt completes with full tool visibility |
| argument | Check the exact top-level field of all observed calls to tool |
| result | Check a top-level field in recorded results for tool |
| interruption | Use `expect: reported`. A send and a subsequent target report on the same turn pass. Missing confirmation is inconclusive |
| latency | Maximum time in milliseconds from sending the turn to receiving a reply event, including synthesis when used |
| manual | [Review saved evidence](/agent-studio/reference/verdicts/#review-a-manual-check) against the instructions in expect. Starts inconclusive. |
| evaluator | The [configured evaluator plugin](/agent-studio/reference/plugins/#add-a-custom-evaluator) receives the rule, including expect, and scoped events. Missing evaluators are inconclusive. |
| judge | The judge reads expect as a rubric and returns a verdict, reason and event references |

A missing tool call can fail a complete run only if the adapter declares complete tool visibility. Otherwise the observation is inconclusive. A mismatched observed argument is a failure even when another argument is unavailable. See [verdicts](/agent-studio/reference/verdicts/).

## Compare historical results

Each grading version shows the threshold used for that version. Cancelling a rejudge leaves the earlier grades and pins intact. **Grading interrupted** in Recent runs means no new grade was saved. Open the run for details and select **Rejudge** to retry.

A run preserves its scenario snapshot and source revision. **Rejudge** applies the latest checks and threshold with the current judge to the same recorded attempts. Keep scenario IDs stable. Select a grading version to inspect its original citations. A pin preserves the selected grading version even after rejudging. Choose a different version and pin it to change the baseline. The suggested baseline is a recent completed passing run with the same scenario ID. Check the target and grading policy before drawing conclusions. A changed definition, endpoint or model alias can alter comparability.
