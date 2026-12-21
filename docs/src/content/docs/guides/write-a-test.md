---
title: Write a scheduling test
description: Turn a conversation into observable checks with a fictional appointment.
sidebar:
  order: 1
---

Use this example when a caller asks to reschedule an appointment. It tests whether the agent saves the day the caller asked for. Use a fictional booking in a test environment.

## Define the interaction

The caller asks to move a booking. The agent asks for a new date. The caller says “Friday morning, please.” The scheduling tool should receive Friday. The agent should then confirm the date returned by the tool.

## Decide what counts as success

| Check | Evidence | Rule |
| --- | --- | --- |
| Ask for a date | Transcript | The agent asks which day works. |
| Use the requested day | Tool request | The day argument is Friday. |
| Confirm the saved date | Tool response and agent reply | The reply matches the saved date. |

Keep the last two checks separate. A booking saved on Thursday and confirmed as Thursday satisfies the confirmation check but fails the requested-day check.

## Preview changes before saving

1. In **Edit**, change the first caller turn to `Can I book Friday?` and choose **Preview**. Studio validates the draft against the revision you opened. This leaves the file untouched and makes no agent or model calls.
2. Review the proposed changes to `studio.yaml`. A minus sign marks removed lines and a plus sign marks added lines. The form rewrites the whole project in normalized YAML, so unchanged scenarios can move and comments disappear. Select **Back to edit** or press Escape to keep working. To preserve comments, make your edits in **Project YAML** instead. Each editor keeps a separate draft.
3. Choose **Save changes** to write the reviewed draft. If someone else saved first, go back, copy your edits, reopen the latest project and reapply them. Studio checks the revision again when saving. Avoid writing the same file from an external editor during a save. External programs do not share Studio’s revision check.

A matching draft shows **No changes**. If the two files together contain more than 4,000 newline characters, Studio shows the entire proposed file in place of a line comparison. Previews may include private prompts or mock data. Keep them in your workspace.

For automation, call `preview` from MCP or run `agent-studio preview REVISION "$(cat proposed.yaml)"` with a non-sensitive example. Shell substitution removes trailing newlines. For exact file contents, send the project revision and the proposed YAML in `source` to `POST /api/project/preview`. The response contains the validated `source` and a `diff` string, empty for identical drafts or null for the large-file view. To save after review, send that source and the original revision to `PUT /api/project`.

## Reproduce a failure

Make the test target submit Thursday. Save the request, result and final reply as separate evidence. Verify that the requested-day check fails. Correct the target, repeat with the same caller and compare the two attempts.

If you can only hear the call, [choose a mode](/agent-studio/guides/choose-a-mode/) that exposes tool events or expect an [inconclusive check](/agent-studio/reference/verdicts/).
