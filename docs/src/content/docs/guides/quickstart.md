---
title: Run your first test
description: Build from source and reproduce a scheduling bug without credentials.
sidebar:
  order: 0
---

Use a Git client with SHA-256 repository support, [uv](https://docs.astral.sh/uv/), Node.js 26 with npm and Python 3.14. This development preview runs on a single trusted workstation. Install from this repository. The package named `agent-studio` on PyPI belongs to a different project.

## Start a workspace

From the checkout, start Studio with one command.

```sh
uv run --locked ags serve
```

The first start needs internet access for the locked Python and browser dependencies. Studio builds the browser app from the trusted checkout when assets are missing or outdated. Enter a new passphrase of at least 12 characters and confirm it. Nothing appears as you type. On later starts, enter the passphrase once to open the same workspace. [Back up your key](/agent-studio/guides/encryption/#back-up-and-recover) separately.

Keep the terminal open and visit [the local console](http://127.0.0.1:8765/). The example uses a deterministic mock and needs no provider keys. For Pipecat voice support, start with `uv run --locked --extra voice ags serve`.

### Choose a workspace

With no path, `ags serve` opens the current directory if it contains `studio.yaml`. Otherwise it opens the default workspace at `~/.local/share/agent-studio/workspace`. If `XDG_DATA_HOME` is an absolute directory, Studio uses that location in place of `~/.local/share`. The directories at the data home, Agent Studio, and workspace levels must belong to you. Only your account may write to the first two or access the workspace. The Agent Studio directory and workspace must be actual directories. The server prints the path it opened.

To choose a different path, use `uv run --locked ags serve ../booking-lab`. If that workspace is new, run `uv run --locked ags init ../booking-lab` once before serving it. On a headless machine, [configure a private key file](/agent-studio/guides/encryption/#use-a-private-key-file) before starting. Installed wheels with bundled browser assets do not need Node or npm at startup.

## Reproduce and fix the regression

1. Choose **Reschedule an appointment**. Leave **Target** set to **demo**. Run the test.
2. Execution completes. The verdict is **Fail**. Select **Book the requested day**. Event 4 shows a request for Thursday despite the caller asking for Friday.
3. Choose **Pin this run**. Select **Run again**, choose **demo-fixed**, add a change reference such as `fix-17` and choose **Run test**.
4. Expect **Pass**. Compare with the pinned run. The caller turns and criteria stayed the same. The tool arguments changed.

To try an unscripted conversation, choose **Interactive** and **Start session**. Type a caller message, wait for a reply and choose **End** to evaluate. The demo only recognizes a few scheduling phrases. [Configure models and speech in Settings](/agent-studio/guides/settings/) or [connect a real agent](/agent-studio/guides/connect/) for natural conversation.

## Navigate recorded evidence

Use **Search workspace** to narrow the scenario list by name or ID. Open a run and select a graded check with an evidence number. Press Enter to move keyboard focus to its first cited event. Studio highlights every citation for that check. Use **Back to check** on the first event to return to the judgment. On small screens, use **Toggle navigation** to reach search.

Use **Add triage note** to start in the owner field. Tab through the disposition and note. Saving or cancelling returns focus to **Add triage note**. Press Escape in a report preview to return to **Preview report** when no publication is running.

If a workspace refresh fails, Studio shows a warning and retries the read automatically. The last visible results can be stale. The warning clears after a successful refresh. A separate action error stays visible until dismissed or you take another action. If a launch request lost its response, check **Recent runs** before starting another test. Automatic refresh never repeats the launch.

## Keep your evidence

Commit `studio.yaml` to your project. Leave `.agent-studio/` private. It holds transcripts, tool data and any [call recordings](/agent-studio/guides/connect/#review-call-audio) you opt to save. [Back up your key separately or migrate an existing plaintext workspace](/agent-studio/guides/encryption/). Stop the server before backing up this directory. Run one server per workspace. To reopen, repeat only the serve command. Use **Settings → Preferences** for the starting view or theme.

## Troubleshooting

- **Browser build failed**. Install Node 26 with npm and verify the checkout can reach your package registry. Read the build error and retry. If you started with the original `agent-studio serve` command from source, use `ags serve` to prepare the browser app.
- **Port in use**. Set `STUDIO_PORT=8766` in the environment of the server and every client. Visit the corresponding local port.
- **Project already exists**. The initialization command refuses to overwrite a definition. Start the server with the existing directory.
- **Invalid project**. Correct `studio.yaml` in your text editor. Check the [schema guide](/agent-studio/reference/definitions/) for required fields.

Next, [control a run with an agent](/agent-studio/guides/automation/) or [write your own checks](/agent-studio/guides/write-a-test/).
