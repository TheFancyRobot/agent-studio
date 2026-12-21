---
title: Test an OpenAI Realtime session
description: Exercise spoken turns and interruptions over WebSocket with a dedicated Realtime model and a separate recognizer.
sidebar:
  order: 9
---

Use **openai-realtime** to test how a model responds to your instructions over a direct [Realtime WebSocket](https://developers.openai.com/api/docs/guides/voice-websockets?voice-api=realtime). Studio sends audio and session instructions to OpenAI. It uses your [recognition profile](/agent-studio/guides/speech-profiles/) to transcribe the returned audio. This target does not run your application's tools or routing logic.

:::caution[Control cost and data sharing]
Each attempt can incur charges. Use fictional content and a test project with spending limits. Any local client with access to Studio can launch an enabled target. Recording and encryption settings cover your local copy of the evidence. Check service retention separately.
:::

## Set up a caller-first session

Install the voice extra with `uv sync --locked --extra voice`. Configure the caller voice and recognition profiles on the Studio server. Create a private JSON file **outside the repository** with a model and voice available to your account. The three fields shown are required. The file can contain up to 64 KiB.

```json
{
  "model": "gpt-realtime",
  "voice": "marin",
  "instructions": "You are a fictional appointment desk. When asked about the next appointment, say it is Thursday at 10 AM. Speak in English."
}
```

Inject `STUDIO_OPENAI_REALTIME_KEY` into the server environment using your secret manager. Do not put it in the file or the test. On a Mac with [on-device recognition](/agent-studio/guides/speech-profiles/#transcribe-replies-on-a-mac), for example, run

```sh
export STUDIO_OPENAI_REALTIME_SETTINGS="$HOME/.config/agent-studio/realtime.json"
export STUDIO_TTS_URL=apple
export STUDIO_STT_URL=apple
.venv/bin/agent-studio serve ../booking-lab
```

Check `.venv/bin/agent-studio project` from another terminal. Expect **openai-realtime** in the available audio targets. This does not open a session. Restart to load a changed file. Keep track of your private settings revision alongside the [change reference](/agent-studio/guides/changes/).

## Inspect a completed reply

Open **Confirm an existing booking** and select **openai-realtime**. Check that you have one attempt and the desired speech profiles. Choose **Run test** once, or use `.venv/bin/agent-studio run confirm --target openai-realtime --wait`. For REST and MCP, use the same target ID. Inspect the transcribed date and time and compare them to the check. An equivalent spoken phrase can still fail a literal text comparison.

Studio uses 24 kHz PCM in both directions. Each scripted line, microphone capture or WAV clip becomes a separate caller turn. Studio disables automatic turn detection and requests a response after sending the complete clip. It waits for the matching response to finish successfully before transcribing it. Cancelled, failed, incomplete and mismatched responses cannot supply a verified reply.

For an [interruption test](/agent-studio/guides/connect/#test-an-interruption), Studio estimates playback from the arrival time and duration of each received audio chunk. A fast response can finish generating while the interruption window is still open. Studio cancels generation if it is still running, truncates the conversation item at the estimated playback position and waits for acknowledgement before requesting another response. This estimate cannot measure what reached a physical speaker.

If playback ends before the scheduled interruption or while an accepted live clip is being prepared, Studio keeps the first reply and sends the clip as a regular turn. Look for **missed** in the interruption event. An expired window can also reject a late upload. Check the saved transcript before trying again. Consult the [Realtime conversation guide](https://developers.openai.com/api/docs/guides/realtime-conversations/) for protocol details.

## Recover from a failed session

- **Target missing or startup failed.** Check the voice extra, file path, model access, key and voice name. Remove extra JSON fields. URLs, custom tool definitions and session overrides are unsupported.
- **Turn failed.** Check whether the session ended or the provider rejected the request. Verify the recognizer separately. Check charges before launching again. A rejudge only uses the evidence already recorded.
- **Unexpected answer.** Check the private instructions and selected speech profiles. Use [local recording](/agent-studio/guides/connect/#review-call-audio) with synthetic data to compare spoken and recognized answers.

The automated checks use a local simulated server. Live Realtime verification remains open.
