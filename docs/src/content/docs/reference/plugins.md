---
title: Install a target plugin
description: Add a third-party backend session with the version 1 Python interface.
---

The preview extension point is a **target adapter**. Plugins run in the same Python process and inherit all of its permissions, including access to provider credentials. Use only reviewed packages. Install in a dedicated environment and pin versions. An enabled plugin needs no frontend rebuild.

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
