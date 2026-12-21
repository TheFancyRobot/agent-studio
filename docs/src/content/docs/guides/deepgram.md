---
title: Test a Deepgram Voice Agent
description: Run an existing Deepgram Settings configuration through a direct audio session and grade the spoken response.
sidebar:
  order: 7
---

The **deepgram** target opens a [Deepgram Voice Agent session](https://developers.deepgram.com/reference/voice-agent/voice-agent) for each attempt. Use it when you have the agent’s full Settings JSON. For Deepgram transcription of another agent’s replies, configure a [speech profile](/agent-studio/guides/speech-profiles/) instead.

:::caution[Confirm settings and spending limits]
Each session can incur charges. Studio sends the complete Settings message, including prompts and any configured functions, to Deepgram. Use a test project and isolated tools. Anyone with access to the local Studio service can run this target. Set provider limits and close interactive sessions promptly. Recording settings in Studio only affect the local copy.
:::

## Prepare a test configuration

Use an existing [Settings message](https://developers.deepgram.com/docs/voice-agent-settings). Keep it in a private file outside the repository. Review the provider choices, endpoint credentials, logging and tool destinations. Use a complete JSON object up to 128 KiB with `"type": "Settings"` and a populated `agent` object. Studio reads it on startup. It does not look up a saved agent ID.

Use matching sample rates of 8000, 16000, 24000 or 48000 Hz, subject to [the selected provider’s audio support](https://developers.deepgram.com/docs/configure-voice-agent). For example, this is the **audio** portion of a configuration.

```json
{
  "input": {"encoding": "linear16", "sample_rate": 16000},
  "output": {"encoding": "linear16", "sample_rate": 16000, "container": "none"}
}
```

A nonempty `agent.greeting` tells Studio to wait for the agent to speak first. Allow up to ten seconds for speech to begin. The greeting is excluded from grading.

## Start and check one attempt

1. Install the voice extra with `uv sync --locked --extra voice`. Set both [speech roles](/agent-studio/guides/speech-profiles/) on the Studio server. The example below uses built-in macOS speech.
2. Inject `STUDIO_DEEPGRAM_AGENT_KEY` into the **server** with a secret manager. This is the Voice Agent API key. Studio does not borrow the recognition key or a model role key. Set the absolute file path and restart Studio.

```sh
export STUDIO_DEEPGRAM_AGENT_SETTINGS="$HOME/.config/agent-studio/desk.json"
export STUDIO_TTS_URL=apple
export STUDIO_STT_URL=apple
.venv/bin/agent-studio serve ../booking-lab
```

3. Choose **deepgram**, check the rate and speaker order and confirm the selected voices. Use one fictional caller turn with one attempt. For the sample project, the equivalent CLI command is `.venv/bin/agent-studio run confirm --target deepgram --wait`. Use the same target in YAML, REST or MCP.
4. Inspect the transcribed audio and, if enabled, [play back the recording](/agent-studio/guides/connect/#review-call-audio). Agent text messages are ignored. A critical tool check can be inconclusive because Studio does not collect Deepgram tool evidence.

## Troubleshoot

- **Setup fails.** Verify the API key, complete Settings object, provider credentials and audio formats. Studio follows the [Welcome and SettingsApplied sequence](https://developers.deepgram.com/docs/voice-agent-message-flow). It does not send caller audio before confirmation. Studio suppresses raw provider errors to keep configuration details private.
- **Agent needs a local function.** A client-side function request stops the attempt, even if Studio is already transcribing the final reply. Studio does not execute code or call URLs from those requests. A server-side integration may still act on the provider side.
- **Interrupted reply.** Completion events have no turn ID. After interrupting, Studio reserves the first completion for the old reply, even after a pause. If audio is buffered at that point, Studio waits 800 ms for replacement speech. A single completion with no further speech leaves that audio **ambiguous**. A verified replacement needs its own completion and a clear break of at least 200 ms. Inspect ambiguous audio in the transcript. It does not count as a verified answer.
- **Long silence.** Studio sends [KeepAlive](https://developers.deepgram.com/docs/agent-keep-alive) during idle intervals. Studio waits for [AgentAudioDone](https://developers.deepgram.com/docs/voice-agent-agent-audio-done) before transcribing a reply, including a greeting. This marks the end of streamed audio. It cannot confirm that a caller heard the entire utterance. If the connection closes or the response times out first, inspect the provider events for a missing completion message. Studio does not grade a partial reply.

**Verification status** — Tested against a local WebSocket server, synthetic audio and a local transcription fixture. Live provider acceptance, audio quality, cost and tool behavior remain unverified.
