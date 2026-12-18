# Agent Studio

A local-first workspace for testing voice agents. Run repeatable conversations, trace a failed assertion to a tool call, and compare results across changes. The browser, command line, REST API and MCP tools share one local service.

**Development preview.** Start with the fictional booking agent. The demo is offline after installation. No provider credentials are required. See the [user guides](https://thefancyrobot.github.io/agent-studio/) and [implementation status](ROADMAP.md).

## Run from source

Use Python 3.12, uv, Node 24 with npm and a Git client that supports SHA-256 repositories. From this checkout on macOS or Linux, run

```sh
npm ci --prefix web
npm run build --prefix web
uv sync --locked --extra voice
.venv/bin/agent-studio init ../booking-lab
.venv/bin/agent-studio serve ../booking-lab
```

Open [Agent Studio](http://127.0.0.1:8765/). Choose **Run test**. The demo deliberately books Thursday instead of Friday. Inspect the failed check, pin the run, then try **Run again** with **demo-fixed**.

Keep the service on a trusted workstation. External agents can invoke live tools. Read the [connection guide](docs/src/content/docs/guides/connect.md) before enabling a provider. Keep local evidence, keys and private scenarios outside the repository.

## Contribute

Use a topic branch and open a pull request against `main`. Read the [contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md). The [Apache License 2.0](LICENSE) covers original project code. Dependencies retain their [own licenses](THIRD_PARTY.md).
