---
title: Mock a local tool
description: Exercise a rejected booking without reaching a live handler.
sidebar:
  order: 5
---

A tool mock supplies a fixed result to a cooperating local agent. It lets you check how the agent responds when a booking fails. The agent still decides when to call the tool and which arguments to use.

:::caution[Check the target]
Only the demo targets and [local plugins that explicitly support mocks](/agent-studio/reference/plugins/#support-mock-responses) can use these settings. Studio cannot replace tools inside Vapi, Retell or an independently running Pipecat bot. Configure those agents and test accounts separately. A mock does not disable other inference or network activity.
:::

## Simulate an unavailable time

1. In a workspace with [example scenarios](/agent-studio/guides/quickstart/#try-the-examples), open **Reschedule an appointment** and select **Edit**. Use **demo-fixed** as the default target.
2. Enable **Mock tool responses**. Replace the **Responses (JSON)** value with the following object.

```json
{
  "reschedule": {
    "saved": false,
    "reason": "slot unavailable"
  }
}
```

3. Save and check the mock label before running. In the transcript, expand the tool call and result. Expect a Friday request, the rejected result and an agent reply explaining that it couldn't save the appointment.
4. A previous check expecting a successful confirmation may fail. To test the rejection, add an **Agent says** check for `couldn't save`. Keep a separate success scenario for the original behavior.

To test a different offer, use `{"reschedule": {"saved": true, "day": "Monday", "time": "11:00"}}`. The demo still requests Friday, but confirms Monday at 11:00. An omitted day or time defaults to the requested slot. A blank or non-text value leaves the time unconfirmed.

Turn off the checkbox and save to remove the replacement. Inspect the target policy first. The normal factory of a plugin with external tools may perform real actions. For a baseline comparison, Studio flags changes in tool policy and mock data.

## Store fixtures in Git

Use fictional data only. Mock responses live in the plain text project file, even when run history is encrypted. Tool results can reach the caller and judge.

Add this field to the scenario in `studio.yaml` or the **Project YAML** editor.

```yaml
mocks:
  reschedule:
    saved: false
    reason: slot unavailable
```

Use one JSON-compatible object per tool. Provide all and only the tool names offered by the target. The full map is limited to 50 tools and 64,000 serialized characters. For numeric IDs outside the safe integer range (−9,007,199,254,740,991 through 9,007,199,254,740,991), use quoted strings such as `"9007199254740993"`. Studio rejects larger magnitudes to prevent rounding in the editor. Delete the field to restore defaults. Null, empty and partial maps are invalid. Each attempt receives a fresh copy.

## Automate safely

Read `project` in the CLI or MCP, or `GET /api/project`. Check `targets.<name>.mock_tools` and the scenario definition. After saving edits, use the **new** project revision when launching.

```sh
.venv/bin/agent-studio run reschedule --target demo-fixed --revision REVISION --wait
```

MCP `run` and `POST /api/runs` also accept `revision`. A mismatch rejects a new launch, including a suite. Reload the definition and review changes before retrying. The browser passes the revision automatically. Reusing the same idempotency key and parameters returns the original run IDs.

If a target override cannot honor every mock, the entire launch is rejected. Select a compatible target or fix the tool names. A mock session failure during execution records an error. Studio never retries that attempt through the normal factory.
