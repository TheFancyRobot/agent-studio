---
title: Install backend plugins
description: Add targets, inference providers, grading, simulated callers and reporting with the version 1 Python interface.
---

Use a **target adapter** for an entire agent session or an **inference plugin** for one model role. Plugins run in the same Python process and inherit all of its permissions, including access to provider credentials. Use only reviewed packages. Install in a dedicated environment and pin versions. An enabled plugin needs no frontend rebuild.

## Try the example

Set up the [example scenarios](/agent-studio/guides/quickstart/#try-the-examples) in `../booking-lab`. Stop the server, then run

```sh
uv pip install --python .venv/bin/python ./examples/echo
STUDIO_PLUGINS=echo .venv/bin/agent-studio serve ../booking-lab
```

Choose **echo** as the target. Each reply repeats the caller's message. The scheduling scenario should not pass. For a passing test, add a single **Agent says** check for a phrase in the caller's first message. Restart without `STUDIO_PLUGINS` to disable the plugin. Running `uv sync` may remove manually installed packages.

## Start a plugin from the example

Copy the [Echo package](https://github.com/TheFancyRobot/agent-studio/tree/main/examples/echo) to a new directory outside the repository. It contains a working template for each of the seven [SDK roles](#declare-a-backend-plugin). Start with one. For example, to build a reporter called `scorecard` follow these steps.

1. Rename the Python package folder from `studio_echo` to `studio_scorecard`. In the copy of `pyproject.toml`, change the distribution name to `studio-scorecard` and the wheel package list to `["studio_scorecard"]`. Keep the build system, Python requirement and version.
2. Replace all entry point tables with these two.

```toml
[project.entry-points."agent_studio.manifests"]
scorecard = "studio_scorecard"
[project.entry-points."agent_studio.reporters"]
scorecard = "studio_scorecard:EchoReporter"
```

3. In `studio_scorecard/agent-studio.json`, set `id` to `scorecard`, `capabilities` to `["reporter"]` and `access` to `[]`. Leave the version, SDK range and empty settings and dependencies unchanged. In `__init__.py`, keep just the `EchoReporter` class. Change the output format in its `render` method.
4. From the Studio repository root with the server stopped, install your copy and validate it. Replace the example path with your package directory.

```sh
uv pip install --python .venv/bin/python ../studio-scorecard
.venv/bin/python -m agent_studio.plugins scorecard
```

Expect `scorecard 0.1.0 compatible with SDK 1`. The check runs against the installed wheel without starting Studio or importing the factories. Exit status 1 means the requested plugin is absent or a declaration failed validation. Use this command in your plugin CI after installing Studio and your wheel in the same environment. Installing a package can itself run code. Use an isolated environment and review the source first. The standalone check disables Pydantic extensions for that process. It cannot isolate arbitrary Python startup code. A damaged environment can still prevent the server from starting. Reinstall in a clean environment if this happens.

5. Verify the factory itself. Start Studio with `STUDIO_REPORTER_PLUGIN=scorecard .venv/bin/agent-studio serve ../booking-lab`. Run a demo suite and [preview the report](/agent-studio/guides/verification/#preview-and-publish-a-launch-report). Check both passing and failing results. Restart without the variable to disable your plugin. Reinstall after edits.

## Inspect a plugin before activation

Install the reviewed wheel in the server environment. Start Studio without enabling it. Open **Settings → Plugins → Backend plugins → Check manifests**, or run `.venv/bin/agent-studio plugins` against the running server. REST clients can use `GET /api/plugins` and MCP clients can call `plugins`. Expand **echo** to check its version, SDK range, capabilities, requested access, dependencies and setting types. Expect **compatible** with SDK 1 and target, inference, judge, simulator, evaluator, reporter and integration capabilities.

Discovery reads installed metadata without importing a plugin. Compatibility checks the SDK range, declared dependencies, required evidence access and factory registrations for every listed capability. It cannot verify that a named Python object exists or behaves correctly. A compatible declaration does not mean the plugin is enabled, tested or trustworthy. Access is self-reported. Studio does not restrict what installed Python code can do. Never include settings values, credentials or private data in a manifest. All clients can read it.

- **Duplicate** means multiple declarations use one ID. Remove the conflicting package.
- **Incompatible** means SDK 1 falls outside the inclusive supported range. Install a compatible release.
- **Missing dependency** means a named distribution is absent. Check the package's installation instructions and install reviewed dependencies yourself.
- **Missing** or **duplicate** role factories mean the named capability has no matching entry point or more than one. Check the group name and plugin ID across installed distributions.
- **Invalid** role registration means the factory does not match the declared distribution, package or object path, or a judge, evaluator or simulator lacks `evidence` access. Fix the package or its declaration and reinstall. The operator can still activate other valid roles independently.
- **Invalid** means the declaration could not be verified. Check package contents, metadata and the schema below. Studio withholds invalid fields. It names the installed distribution only when its name matches independent installation metadata. **Package unverified** means Studio could not establish that match. Run `python -m agent_studio.plugins <id>` in the server environment for each reviewed registration. Replace `<id>` with the entry point name under `agent_studio.manifests`, which can differ from the wheel name. Reinstall from a regular wheel if an editable installation omits the manifest from its file list.

If a plugin is missing, check the server environment for broken packages and duplicate installations. Studio skips unreadable entry point lists so other plugins remain usable. Install the wheel with a package manager. Loading a manifest directly from a ZIP archive is unsupported and reports **Invalid**.

After fixing a package, restart Studio and check again. If a selected plugin prevents startup, remove its operator selection first. Older SDK 1 target and inference plugins without a manifest still work but do not appear here. Disable them through their existing operator settings.

## Run a custom judge and simulated caller

Install the example wheel above. With the existing server stopped, start a local workspace using a clean environment without other judge or caller settings.

```sh
STUDIO_PLUGINS=echo STUDIO_JUDGE_PLUGIN=echo STUDIO_CALLER_PLUGIN=echo \
  .venv/bin/agent-studio serve ../booking-lab
```

Under **Project YAML**, add the following item to `scenarios`. Preview the change and save.

```yaml
- id: echo-review
  name: Check a follow-up
  target: echo
  turns: [Hello]
  persona: Friday morning
  max_turns: 3
  checks:
    - name: Repeat the follow-up
      kind: judge
      expect: Friday morning
```

Run **Check a follow-up** or use `agent-studio run echo-review --wait`. Expect four events. After the scripted greeting the simulator sends its persona once, then stops. The example judge compares the last reply with the expected text and cites event 4. Change only `expect` and **Rejudge**. The new grade should fail with the same citation and no new turns.

These are workspace-wide choices. The judge receives the criterion and a copy of the events in scope for each judge check. The simulator receives the persona and a copy of the attempt so far, including tool data. Use reviewed code and fictional examples. These copies protect the recorded data from accidental edits. Plugins still have full process access.

To use just one role, set only its plugin variable. Remove the corresponding `STUDIO_JUDGE_` or `STUDIO_CALLER_` model URL, model, key and workspace key selection first. A conflict stops startup. Remove the plugin variable and restart to disable that role. Project and run details identify the plugin and version. Previously recorded grades remain readable.

### Implement either role

Register a no-argument factory in the same distribution as a [matching manifest](#declare-a-backend-plugin). Declare the relevant capabilities and include `evidence` in `access`. Studio refuses to load a judge or simulator without that declaration, even when its package and SDK versions are compatible. Use one or both of these entry point groups.

```toml
[project.entry-points."agent_studio.judges"]
lab = "studio_lab:LabJudge"
[project.entry-points."agent_studio.simulators"]
lab = "studio_lab:LabCaller"
```

- Implement `async judge(criterion, events)` and return `agent_studio.sdk.Judgment`. Supply a nonempty reason and at least one event ID from the supplied scope. Invalid output, missing citations and provider errors yield an inconclusive check.
- Implement `async next_turn(persona, events)`. Return a nonblank string of up to 8,000 characters or Python `None` to end the simulation. Invalid output or provider errors stop execution. Grading still uses the recorded evidence.
- Keep per-run state out of the factory result. The server shares it across concurrent sessions. Both methods have a 90-second cooperative timeout. Use asynchronous I/O and let cancellation propagate. See the [working example](https://github.com/TheFancyRobot/agent-studio/blob/main/examples/echo/studio_echo/__init__.py).

## Add a custom evaluator

An evaluator receives a complete rule and the events for its selected turn, or the whole attempt if no turn is set. Use one for a deterministic domain rule such as counting replies. A judge receives only the criterion text and scoped events.

1. Install the example wheel. Start Studio with `STUDIO_PLUGINS=echo STUDIO_EVALUATOR_PLUGIN=echo .venv/bin/agent-studio serve ../booking-lab`. Use a workspace without a configured caller or judge for this example.
2. Edit **Confirm an existing booking**, select **echo** and choose **Evaluator plugin** for the rule. Name the check `Count replies` and enter `1` under **Expected value**. Save and run it. The example counts one reply and cites its event. A different expected count fails.
3. Open the run to inspect the result. Stop Studio and restart with just `STUDIO_PLUGINS=echo`. **Rejudge** the saved run. With the evaluator unavailable the new grade is inconclusive. The earlier grade and recorded replies stay unchanged.

Register a no-argument factory under `agent_studio.evaluators`, for example `lab = "studio_lab:LabEvaluator"`. Declare `evaluator` in `capabilities` and `evidence` in `access`. Return an SDK 1 object with an asynchronous `evaluate(rule, events)` method and a matching package version. Return a validated `Judgment` citing only supplied event IDs. Invalid output, missing evidence and plugin errors produce inconclusive results. The same cooperative timeout and process permissions apply as for judges.

The operator selects one evaluator per workspace process. Scenario files can specify `kind: evaluator` and an expected value. Treat rule fields and events as untrusted data. Never interpret them as commands, credentials, file paths or network destinations.

## Render and deliver launch reports

After [installing the example](#try-the-example), restart the server with either or both roles enabled.

```sh
STUDIO_REPORT_DESTINATION_LABEL="Echo memory" STUDIO_REPORTER_PLUGIN=echo STUDIO_INTEGRATION_PLUGIN=echo .venv/bin/agent-studio serve ../booking-lab
```

Run the booking suite against **demo** and [preview its report](/agent-studio/guides/verification/#preview-and-publish-a-launch-report). Expect `Decision block. Passed 1. Failed 1. Incomplete 0.` Publishing to **echo** records the request in process memory only. It sends nothing over the network. Restart without these variables to restore JSON previews with delivery disabled.

Set `STUDIO_REPORT_DESTINATION_LABEL` to a public recipient name. With delivery enabled, the preview includes this label as `destination`. Use up to 64 letters, spaces and hyphens, with at most 24 consecutive non-space characters. Missing or invalid labels show as unknown. Never put a secret, URL or customer detail in this field. It only describes the destination. Studio cannot see routing changes inside a plugin. Update the label and restart Studio when changing recipients.

Register the appropriate no-argument factories and declare matching capabilities in the [manifest](#declare-a-backend-plugin). Each factory returns an SDK 1 object with a matching release version. Declare any network, file or credential access. Configure destinations and secrets outside test definitions.

```toml
[project.entry-points."agent_studio.reporters"]
lab = "studio_lab:LabReporter"
[project.entry-points."agent_studio.integrations"]
lab = "studio_lab:LabIntegration"
```

- **reporter** implements `async render(results)`. Expect a list containing one [gate summary](/agent-studio/guides/verification/#try-a-passing-and-a-failing-gate). Studio passes no raw events, recordings, change references, notes or credentials in this argument. Return nonblank plain text of at most 16,000 characters. Use line feeds for newlines. Tabs and ordinary right-to-left text are supported. Studio rejects terminal controls and explicit bidirectional formatting controls. Rendering must have no delivery side effects.
- **integration** implements `async publish(report, request_id)`. Accept the exact preview string and return Python `None` on acceptance. Persistently deduplicate on the request ID at the destination. Identical previews for members of the same launch share the ID when plugin identities match. Changed text, destination labels or plugin versions produce a different ID. Keep output deterministic and check for prior delivery before retrying.

Studio applies a cooperative ten-second timeout per operation and suppresses plugin exception details. A failed render produces no token. Publication consumes the token before contacting the integration. Overlapping sends with the same ID are rejected within the process. A timeout can follow a successful delivery. Studio has no durable outbound queue or delivery ledger.

## Declare a backend plugin

Add this entry alongside the factory entries in `pyproject.toml`. The value names the top-level Python package. The key must match the factory ID. Keep the factories in that package or its submodules. Use a distinct package name so another installation cannot shadow it.

```toml
[project.entry-points."agent_studio.manifests"]
echo = "studio_echo"
```

Include `studio_echo/agent-studio.json` in the wheel and its file list. Keep it at or below 64 KiB and match the installed distribution version. Duplicate JSON keys invalidate the entire declaration.

```json
{
  "id": "echo",
  "version": "0.1.0",
  "sdk_min": 1,
  "sdk_max": 1,
  "capabilities": ["target", "inference"],
  "settings": {},
  "dependencies": [],
  "access": []
}
```

Use a unique ID starting with a lowercase letter followed by lowercase letters, digits, underscores or hyphens, up to 64 characters total. Give each setting a public name and a type of `string`, `integer`, `number`, `boolean` or `secret`. For example, `{"api_key": "secret"}` describes a setting without supplying it. List distribution names in `dependencies`. Put version constraints in package metadata. Choose requested access from `network`, `credentials`, `files`, `microphone` and `evidence`.

The [public Python SDK](https://github.com/TheFancyRobot/agent-studio/blob/main/src/agent_studio/sdk.py) defines the following contracts. All seven capabilities have runtime entry points.

| Capability | SDK object | Task |
| --- | --- | --- |
| target | Adapter | Create isolated agent sessions |
| inference | Inference | Complete a model request |
| evaluator | Evaluator | Check events against a rule and return a Judgment |
| judge | Judge | Grade events against a criterion with evidence IDs |
| simulator | Simulator | Generate the next turn or return None to stop |
| reporter | Reporter | Render results as text |
| integration | Integration | Publish a report with a request ID |

Studio checks declared compatibility and capability before importing a selected factory. Return the correct SDK object with integer API version 1. For a declared plugin, set the returned object’s `version` to the same release as the manifest. This keeps the run history consistent with the inspected package. Keep the plugin release version separate from the SDK version. A breaking contract change requires a new SDK version. Studio will announce deprecations and publish migration instructions before removing support. Keep original run evidence readable after disabling or upgrading a plugin.

## Build an adapter

Start from the [standalone example](https://github.com/TheFancyRobot/agent-studio/tree/main/examples/echo). Register a factory under the Python entry point group `agent_studio.targets`. Use a short unique ID such as `lab-echo`. The server loads target factories only for IDs named in the operator's comma-separated allowlist. It refuses duplicate IDs, built-in collisions and unsupported API versions.

The entry point returns an `agent_studio.sdk.Adapter` with a version and a session factory. The factory returns a new session per attempt.

1. **start** opens a connection. Keep credentials in the operator environment. Never emit them in an event.
2. **turn(text)** is an async generator. Yield **Event** objects with kind `agent`, `tool`, `result` or `recognition`. Use `generated` for a draft when scoring a separate audio transcript. Include the tool name and structured data separately. A turn must yield an agent response. Finish the generator when the entire response has arrived.
3. **close** releases resources after success, cancellation or a partial startup. Keep it safe to call after failed initialization.

Use `tool_policy="external"` whenever real side effects are possible. Use `tools_visible=True` only if every call is observable. Otherwise absent evidence may be scored incorrectly. Verify timeouts, incomplete events, repeated turns and cancellation against a controlled endpoint before enabling the plugin for live tests.

A fully mocked text adapter can declare `decision_prefix=True` with `tool_policy="mock"`, `tools_visible=True` and a `mock_factory` that returns a `DecisionSession`. Its `decide(prefix, text)` method receives reviewed `PrefixMessage` values and one candidate string. Use the prefix as context and yield only candidate events. Yield the existing mock tool and result events when appropriate. A decision session must never dispatch live tools or replay the prefix to another service. A mock session that omits the decision method is closed before startup.


## Add an inference provider

The example package also registers an echo model. After installing it, try the following with Studio stopped.

```sh
unset STUDIO_TARGET_KEY
STUDIO_TARGET_URL=plugin:echo STUDIO_TARGET_MODEL=echo .venv/bin/agent-studio serve ../booking-lab
```

Select **chat**. Expect the same echoed reply as above. The echo inference factory only supports the target role. Remove the model settings and restart to disable it. The target allowlist and inference selections are independent. A scenario cannot name a Python package to load.

For your own provider, add an installed entry point and a synchronous factory. The name must start with a lowercase letter and may contain lowercase letters, digits, underscores and hyphens up to 64 characters.

```toml
[project.entry-points."agent_studio.inference"]
lab = "your_package:inference"
```

```python
from agent_studio.sdk import Inference

def inference(*, role, model):
    async def complete(messages, structured):
        # Implement request in your package using the selected model.
        return await request(model, messages, json_mode=structured)

    return Inference(complete, "1.0.0")
```

- Set the relevant [role URL](/agent-studio/guides/inference/) to `plugin:lab` and set its model ID. The factory receives `TARGET`, `CALLER` or `JUDGE` and the model ID at startup. Reject unsupported roles there. Studio records the plugin name, version and model, so use public identifiers. Supply secrets via your package’s own settings. Studio rejects a leftover role key.
- Treat the list of role and content dictionaries as untrusted input. Each call receives a copy. Return nonempty text up to 64,000 characters. Support concurrent requests and cancellation, and yield control during network operations. Studio applies a 90-second timeout to each asynchronous request.
- For `structured=True` return a JSON string containing an outcome, a reason and an evidence array of integer event IDs, following the judge prompt. Studio validates citations and preserves inconclusive results when the response is invalid. Rejudging calls only the judge. Never log prompts, transcripts or credentials.

## Support mock responses

A local adapter can expose [fixed tool results](/agent-studio/guides/mocks/) by supplying two optional arguments on the v1 contract. In this example, the plugin implements both session classes.

```python
from agent_studio.sdk import Adapter

def register():
    return Adapter(
        factory=LiveBookingSession,
        version="2",
        tool_policy="external",
        tools_visible=True,
        mock_tools=("reschedule",),
        mock_factory=MockBookingSession,
    )
```

`MockBookingSession(responses)` receives a fresh dictionary of response objects for each attempt. Connect only replacement handlers to this session. Return `responses["reschedule"]` for that tool and emit the actual arguments and returned data as separate `tool` and `result` events. Treat the data as untrusted. Never interpret it as code, credentials or endpoint configuration. Fail on unknown tools without invoking the live handler.

The normal factory is used when a scenario omits mocks. Studio checks declared tool names and chooses the factory, but it cannot sandbox a plugin. Test with live handlers that raise if called, including cancellation, failed startup and repeated attempts. See the [demo implementation](https://github.com/TheFancyRobot/agent-studio/blob/main/src/agent_studio/adapters.py) for a credential-free example.
