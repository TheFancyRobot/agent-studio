# Agent Studio

A local-first workspace for testing voice agents. Run repeatable conversations, trace a failed assertion to a tool call, and compare results across changes. The browser, command line, REST API and MCP tools share one local service.

**Development preview.** Start with your own scenario or try the optional offline examples. See the [user guides](https://thefancyrobot.github.io/agent-studio/) and [implementation status](ROADMAP.md).

## Run from source

Use Python 3.14, [uv](https://docs.astral.sh/uv/concepts/projects/run/), Node 26 with npm, and a Git client with SHA-256 support. From this checkout on macOS or Linux, run

```sh
uv run --locked ags serve
```

On the first start, uv installs the Python packages and Studio builds the browser app from the checkout. Choose a passphrase to create an encrypted workspace. Keep the terminal open. Enter **y** at the optional [keychain prompt](docs/src/content/docs/guides/encryption.md#remember-a-passphrase) to unlock automatically on later starts. Press Enter to keep unlocking manually.

Open [Agent Studio](http://127.0.0.1:8765/). New workspaces start empty. Choose **Create scenario** to define your first test. To try the [offline walkthrough](docs/src/content/docs/guides/quickstart.md#try-the-examples) without provider credentials, choose **Add example scenarios**. This adds two fictional tests and a suite. Nothing runs until you start a test.

Choose **Workspaces → Add workspace** to [use a local repository or clone a remote](docs/src/content/docs/guides/workspaces.md#add-a-repository-in-the-browser). Choose **Open** and set a passphrase for a new checkout. Use **Switch** to move between running workspaces in the same tab. [Close an idle workspace](docs/src/content/docs/guides/workspaces.md#open-and-switch-workspaces) when you finish. Each keeps its own history and accounts.

You can also [start with a provider layout](docs/src/content/docs/guides/workspaces.md#choose-a-provider-starter), [map an existing repository with `studio.config.yml`](docs/src/content/docs/guides/workspaces.md#map-an-existing-repository) or try the [offline example](examples/workspace).

[Configure models, speech and provider accounts](docs/src/content/docs/guides/settings.md) from **Settings → Integrations**. For [local Wyoming transcription](docs/src/content/docs/guides/speech-profiles.md#start-faster-whisper-with-studio), save the address and review the optional Faster Whisper download. Keep the service on a trusted workstation. External agents can invoke live tools. Read the [connection guide](docs/src/content/docs/guides/connect.md) before enabling a provider. Keep local evidence, keys and private scenarios outside the repository.

For a hosted example, [deploy the Juniper Pizza squad](docs/src/content/docs/guides/vapi-pizza.md) with your Vapi test profile and try the four included scenarios. For an existing [Retell voice agent](docs/src/content/docs/guides/retell.md), start with `uv run --locked --extra voice --extra retell ags serve` and enable voice on its saved account.

To test an [ElevenLabs agent](docs/src/content/docs/guides/elevenlabs.md) or [OpenAI Realtime](docs/src/content/docs/guides/realtime.md), use the voice extra and open **Settings → Integrations → Provider accounts**. Verify access, configure caller speech and transcription, then select the saved voice target in **Test setup**. Saving starts no call.

For the optional team preview, [test passkey sign-in](docs/src/content/docs/reference/passkeys.md) separately. Signing in lists accessible environments and optionally shows [published test catalogs](docs/src/content/docs/reference/team-projects.md). Use a [separate team worker](docs/src/content/docs/reference/team-jobs.md) to approve and execute queued tests. Keep the local workspace private.

## Contribute

Use a topic branch and open a pull request against `main`. Read the [contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md). The [Apache License 2.0](LICENSE) covers original project code. Dependencies retain their [own licenses](THIRD_PARTY.md).
