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

## Reproduce a failure

Make the test target submit Thursday. Save the request, result and final reply as separate evidence. Verify that the requested-day check fails. Correct the target, repeat with the same caller and compare the two attempts.

If you can only hear the call, [choose a mode](/agent-studio/guides/choose-a-mode/) that exposes tool events or expect an [inconclusive check](/agent-studio/reference/verdicts/).
