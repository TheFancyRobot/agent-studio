# Agent Studio

A local-first workspace for testing voice agents. Run repeatable conversations, trace a failed assertion to a tool call, and compare results across changes. The browser, command line, REST API and MCP tools share one local service.

**Development preview.** Start with the fictional booking agent. The demo is offline after installation. No provider credentials are required. See the [user guides](https://thefancyrobot.github.io/agent-studio/) and [implementation status](ROADMAP.md).

## Run from source

Use Python 3.14, uv, Node 26 with npm and a Git client that supports SHA-256 repositories. New workspaces encrypt local evidence by default. Choose a passphrase at initialization and enter it each time the server starts. No OS keychain is required. For headless use, [configure a key file](docs/src/content/docs/guides/encryption.md#use-a-private-key-file). Existing workspaces can [opt in with a verified backup](docs/src/content/docs/guides/encryption.md#encrypt-an-existing-workspace). From this checkout on macOS or Linux, run

```sh
npm ci --prefix web
npm run build --prefix web
uv sync --locked --extra voice
.venv/bin/agent-studio init ../booking-lab
.venv/bin/agent-studio serve ../booking-lab
```

Open [Agent Studio](http://127.0.0.1:8765/). Choose **Run test**. The demo deliberately books Thursday instead of Friday. Inspect the failed check, pin the run, then try **Run again** with **demo-fixed**.

[Configure models, speech and provider accounts](docs/src/content/docs/guides/settings.md) from **Settings → Integrations**. Keep the service on a trusted workstation. External agents can invoke live tools. Read the [connection guide](docs/src/content/docs/guides/connect.md) before enabling a provider. Keep local evidence, keys and private scenarios outside the repository.

For the optional team preview, [test passkey sign-in](docs/src/content/docs/reference/passkeys.md) separately. Signing in lists accessible environments and optionally shows [published test catalogs](docs/src/content/docs/reference/team-projects.md). Use a [separate team worker](docs/src/content/docs/reference/team-jobs.md) to approve and execute queued tests. Keep the local workspace private.

## Contribute

Use a topic branch and open a pull request against `main`. Read the [contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md). The [Apache License 2.0](LICENSE) covers original project code. Dependencies retain their [own licenses](THIRD_PARTY.md).
