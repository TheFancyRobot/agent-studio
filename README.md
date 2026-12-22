# Agent Studio

A local-first workspace for testing voice agents. Run repeatable conversations, trace a failed assertion to a tool call, and compare results across changes. The browser, command line, REST API and MCP tools share one local service.

**Development preview.** Start with the fictional booking agent. The demo is offline after installation. No provider credentials are required. See the [user guides](https://thefancyrobot.github.io/agent-studio/) and [implementation status](ROADMAP.md).

## Run from source

Use Python 3.14, [uv](https://docs.astral.sh/uv/concepts/projects/run/), Node 26 with npm, and a Git client with SHA-256 support. From this checkout on macOS or Linux, run

```sh
uv run --locked ags serve
```

On the first start, uv installs the Python packages and Studio builds the browser app from the checkout. Choose a passphrase to create the encrypted demo workspace. Keep the terminal open. Later starts use the same workspace and ask for its passphrase once.

Open [Agent Studio](http://127.0.0.1:8765/). Choose **Run test**. The demo deliberately books Thursday instead of Friday. Inspect the failed check, pin the run, then try **Run again** with **demo-fixed**.

[Configure models, speech and provider accounts](docs/src/content/docs/guides/settings.md) from **Settings → Integrations**. Keep the service on a trusted workstation. External agents can invoke live tools. Read the [connection guide](docs/src/content/docs/guides/connect.md) before enabling a provider. Keep local evidence, keys and private scenarios outside the repository.

For a hosted example, [deploy the Juniper Pizza squad](docs/src/content/docs/guides/vapi-pizza.md) with your Vapi test profile and verify its pricing tool against a finished call.

For the optional team preview, [test passkey sign-in](docs/src/content/docs/reference/passkeys.md) separately. Signing in lists accessible environments and optionally shows [published test catalogs](docs/src/content/docs/reference/team-projects.md). Use a [separate team worker](docs/src/content/docs/reference/team-jobs.md) to approve and execute queued tests. Keep the local workspace private.

## Contribute

Use a topic branch and open a pull request against `main`. Read the [contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md). The [Apache License 2.0](LICENSE) covers original project code. Dependencies retain their [own licenses](THIRD_PARTY.md).
