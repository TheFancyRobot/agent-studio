---
title: Install backend plugins
description: Add target sessions and inference providers with the version 1 Python interface.
---

Use a **target adapter** for an entire agent session or an **inference plugin** for one model role. Plugins run in the same Python process and inherit all of its permissions, including access to provider credentials. Use only reviewed packages. Install in a dedicated environment and pin versions. An enabled plugin needs no frontend rebuild.

## Try the example

From a [source installation](/agent-studio/guides/quickstart/) with the server stopped, run

```sh
uv pip install --python .venv/bin/python ./examples/echo
STUDIO_PLUGINS=echo .venv/bin/agent-studio serve ../booking-lab
```

Choose **echo** as the target. Each reply repeats the caller's message. The scheduling scenario should not pass. For a passing test, add a single **Agent says** check for a phrase in the caller's first message. Restart without `STUDIO_PLUGINS` to disable the plugin. Running `uv sync` may remove manually installed packages.

## Build an adapter

Start from the [standalone example](https://github.com/TheFancyRobot/agent-studio/tree/main/examples/echo). Register a factory under the Python entry point group `agent_studio.targets`. Use a short unique ID such as `lab-echo`. The server resolves installed metadata only for IDs named in the operator's comma-separated allowlist. It refuses duplicate IDs, built-in collisions and unsupported API versions.

The entry point returns an `agent_studio.sdk.Adapter` with a version and a session factory. The factory returns a new session per attempt.

1. **start** opens a connection. Keep credentials in the operator environment. Never emit them in an event.
2. **turn(text)** is an async generator. Yield **Event** objects with kind `agent`, `tool`, `result` or `recognition`. Use `generated` for a draft when scoring a separate audio transcript. Include the tool name and structured data separately. A turn must yield an agent response. Finish the generator when the entire response has arrived.
3. **close** releases resources after success, cancellation or a partial startup. Keep it safe to call after failed initialization.

Use `tool_policy="external"` whenever real side effects are possible. Use `tools_visible=True` only if every call is observable. Otherwise absent evidence may be scored incorrectly. Verify timeouts, incomplete events, repeated turns and cancellation against a controlled endpoint before enabling the plugin for live tests.

## Add an inference provider

The example package also registers an echo model. After installing it, try the following with Studio stopped.

```sh
unset STUDIO_TARGET_KEY
STUDIO_TARGET_URL=plugin:echo STUDIO_TARGET_MODEL=echo .venv/bin/agent-studio serve ../booking-lab
```

Select **chat**. Expect the same echoed reply as above. This example only supports the target role. Remove the model settings and restart to disable it. The target allowlist and inference selections are independent. A scenario cannot name a Python package to load.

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
