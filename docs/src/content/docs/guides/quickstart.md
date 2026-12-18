---
title: Run your first test
description: Build from source and reproduce a scheduling bug without credentials.
sidebar:
  order: 0
---

Use a Git client with SHA-256 repository support, [uv](https://docs.astral.sh/uv/), Node.js 26 with npm and Python 3.14. This development preview runs on a single trusted workstation. Install from this repository. The package named `agent-studio` on PyPI belongs to a different project.

## Start a workspace

New workspaces encrypt local history by default. Unlock macOS Keychain or Linux Secret Service before initialization. On a headless machine, [set up a private key file](/agent-studio/guides/encryption/#choose-where-to-keep-the-key) after `uv sync` and before `init`.

```sh
git clone https://github.com/TheFancyRobot/agent-studio.git
cd agent-studio
npm ci --prefix web
npm run build --prefix web
uv sync --locked --extra voice
.venv/bin/agent-studio init ../booking-lab
.venv/bin/agent-studio serve ../booking-lab
```

Open [the local console](http://127.0.0.1:8765/). The example uses a deterministic mock and needs no provider keys. The voice extra installs Pipecat. Omit `--extra voice` for the demo or HTTP adapters.

## Reproduce and fix the regression

1. Choose **Reschedule an appointment**. Leave **Target** set to **demo**. Run the test.
2. Execution completes. The verdict is **Fail**. Select **Book the requested day**. Event 4 shows a request for Thursday despite the caller asking for Friday.
3. Choose **Pin this run**. Select **Run again**, choose **demo-fixed**, add a change reference such as `fix-17` and choose **Run test**.
4. Expect **Pass**. Compare with the pinned run. The caller turns and criteria stayed the same. The tool arguments changed.

To try an unscripted conversation, choose **Interactive** and **Start session**. Type a caller message, wait for a reply and choose **End** to evaluate. The demo only recognizes a few scheduling phrases. [Connect a real agent](/agent-studio/guides/connect/) for natural conversation.

## Keep your evidence

Commit `studio.yaml` to your project. Leave `.agent-studio/` private. It holds transcripts, tool data and any [call recordings](/agent-studio/guides/connect/#review-call-audio) you opt to save. [Back up your key separately or migrate an existing plaintext workspace](/agent-studio/guides/encryption/). Stop the server before backing up this directory. Run one server per workspace. To reopen, repeat only the serve command. Use **Preferences** for the starting view or theme.

## Troubleshooting

- **Page not found**. Build the frontend before starting the server, then restart it. A source checkout excludes compiled assets.
- **Port in use**. Set `STUDIO_PORT=8766` in the environment of the server and every client. Visit the corresponding local port.
- **Project already exists**. The initialization command refuses to overwrite a definition. Start the server with the existing directory.
- **Invalid project**. Correct `studio.yaml` in your text editor. Check the [schema guide](/agent-studio/reference/definitions/) for required fields.

Next, [control a run with an agent](/agent-studio/guides/automation/) or [write your own checks](/agent-studio/guides/write-a-test/).
