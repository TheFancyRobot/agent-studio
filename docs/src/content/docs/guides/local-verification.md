---
title: Verify a local agent across four clients
description: Start a Pipecat evaluation from MCP, follow it in the browser and confirm the same evidence with REST and the CLI.
sidebar:
  order: 4
---

This exercise proves the local text workflow with a real judge. It makes no phone calls. The sample agent deliberately requests the wrong day on one endpoint and the correct day on another.

## Prepare the test

1. Set up [the example workspace](/agent-studio/guides/quickstart/#try-the-examples) at `../booking-lab` with `uv run --locked ags init ../booking-lab --examples`. Start it with `uv run --locked --extra voice ags serve ../booking-lab`, complete the quickstart and stop the Studio server. Keep the same unlock method when restarting.
2. Have Ollama serving `qwen2.5:7b` locally at port 11434. Check the installed tag with `ollama list`. A different model can produce different judgments. Install the [example plugin](/agent-studio/reference/plugins/) before disconnecting from external networks.
3. In **Reschedule an appointment**, keep the original checks and append this item to its `checks` list in `../booking-lab/studio/scenarios/reschedule.yaml` (or `studio.yaml` for a single-file project). Match the indentation of the other checks.

```yaml
- name: Confirm day
  kind: judge
  expect: Does the day in the reschedule tool argument and the final agent reply match the day requested by the caller? Cite the actual id values of the caller request, tool event and final agent reply in evidence.
```

Use a trusted test machine. For an offline check, restrict the test processes to loopback after installation. Leave the model service running locally. Start the fictional agent from the repository root in its own terminal.

```sh
.venv/bin/python examples/pipecat/booking.py
```

In another terminal, run the following commands from the same repository. Omit the plugin setting if you skipped the plugin installation.

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:19834/eval
export STUDIO_JUDGE_URL=http://127.0.0.1:11434/v1
export STUDIO_JUDGE_MODEL=qwen2.5:7b
export STUDIO_PLUGINS=echo
.venv/bin/agent-studio serve ../booking-lab
```

## Trace one run

Open the [console](http://127.0.0.1:8765/) and enable **Follow**. Connect an [MCP client](/agent-studio/guides/automation/) to `.venv/bin/agent-studio mcp`. Invoke `run` twice with exactly these arguments.

```json
{"selection":"reschedule","target":"pipecat","change":"before","key":"booking-before"}
```

Both responses should contain the same run ID. The browser should open the run automatically. Save the URL. Once the test finishes, replace `RUN_ID` below and compare the results.

```sh
curl -fsS http://127.0.0.1:8765/api/runs/RUN_ID
.venv/bin/agent-studio show RUN_ID
```

Expect the same attempt events, tool arguments and grades. The actor is `mcp`. The caller asks for Friday, but the tool requests Thursday. Open the failed argument check and inspect its evidence. Review the judge's citations independently.

## Verify the fix

Stop Studio, keep the agent running, and restart Studio in the same shell.

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:19834/fixed
.venv/bin/agent-studio serve ../booking-lab
```

Reopen the saved URL. The failed run should still be there. Enable **Follow** again and call MCP `run` with `change` set to `after` and a fresh key such as `booking-after`. Keep the same selection and target. The new tool argument should be Friday and all checks should pass. Reusing the old request and key returns the old ID.

- **Inconclusive judge.** Check the endpoint, installed model and cited event IDs. A real local model can return invalid citations. Keep the inconclusive result. If you revise the rubric, rerun both endpoints with the same revised definition and new keys.
- **Test cancellation.** Start a manual Pipecat session, wait for input and call `.venv/bin/agent-studio cancel RUN_ID`. Check for cancelled execution, verify that the bot's worker finishes, then start another session.
- **Verify the plugin.** Repeat the four-client check with target `echo` and a fresh key. Expect completed execution and repeated caller text. The booking evaluation should fail because Echo cannot schedule an appointment.

Stop the test server and sample agent when finished. Keep raw results on the test workstation.
