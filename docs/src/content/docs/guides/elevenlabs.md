---
title: Test an ElevenLabs voice agent
description: Send caller audio to a test agent, transcribe its spoken replies and verify results without using provider transcripts.
sidebar:
  order: 8
---

Use the **elevenlabs** target for a deployed [ElevenLabs agent](https://elevenlabs.io/docs/eleven-agents/libraries/web-sockets). To synthesize caller speech for a different target, use an [ElevenLabs speech profile](/agent-studio/guides/speech-profiles/#use-a-hosted-caller-voice).

:::caution[Use a test agent]
Opening a conversation can cost money, even if setup fails or no check passes. Each attempt opens a new conversation. Anyone with access to this Studio service can launch one. Configure spending limits, retention and safe tools at the provider. Studio cannot intercept the agent’s server-side actions. Disabling local recording does not change provider retention.
:::

## Prepare a single test

Use an isolated agent with **16 kHz PCM** input and output. In the agent’s [client events](https://elevenlabs.io/docs/eleven-agents/customization/events/client-events), enable `audio`, `interruption` and `agent_response_complete`. For a saved profile, Studio checks the agent before requesting a signed URL. If the agent reports its event list, it must include both `audio` and `agent_response_complete`. Studio checks the session audio formats before sending caller speech. It does not supply dynamic variables, configuration overrides or client tools.

1. Start Studio with the voice extra. Under **Settings → Integrations**, configure [Caller voice and Reply transcription](/agent-studio/guides/speech-profiles/). The caller voice can be local even when the agent runs at ElevenLabs.
2. In **Provider accounts**, choose **Add account → ElevenLabs Agents**. Enter a profile name such as `qa` and a key with permission to read the test agents and obtain signed conversation URLs. This key is separate from any speech profile.
3. Choose **Verify and save**. Studio lists [active agents](https://elevenlabs.io/docs/api-reference/agents/list) without opening a session. Check the target count. Complete any missing speech setup, then choose **Back to workspace**.
4. In **Test setup → Target**, choose the agent under **ElevenLabs Agents · qa**. Confirm the profile, name and **Voice** mode. Use **Refresh targets** to pick up new agents. No restart is needed.

At launch Studio [reads the selected agent](https://elevenlabs.io/docs/api-reference/agents/get) to check its ID, audio formats and current first message. It stops before requesting a session if the agent is archived or set to text only. A nonblank message tells Studio to listen for a greeting. A blank message lets the caller speak first. When ElevenLabs returns a version ID, Studio requests a [signed URL](https://elevenlabs.io/docs/api-reference/conversations/get-signed-url) for that version so a traffic split cannot change who speaks first. Each attempt reads the settings again. A successful catalog lookup alone cannot verify these steps.

## Use a server-configured agent

For a single public agent or an existing server configuration, the independent target `elevenlabs` remains available alongside saved profiles. Choose the greeting setting to match the agent.

1. Install the voice extra with `uv sync --locked --extra voice` and configure [both speech profiles](/agent-studio/guides/speech-profiles/). Use a local recognizer to keep the reply audio on your machine after receiving it.
2. On the **server**, set `STUDIO_ELEVENLABS_AGENT_ID` to the test agent ID. For a private agent, inject `STUDIO_ELEVENLABS_AGENT_KEY` with a secret manager. Studio requests a [signed URL](https://elevenlabs.io/docs/api-reference/conversations/get-signed-url) for each attempt. With no key it uses the public connection. The caller voice key is separate.
3. Use `STUDIO_ELEVENLABS_AGENT_GREETING=1` (default) if the agent speaks first. Choose `0` if the caller should begin. Restart Studio.

Example for a Mac with [on-device recognition](/agent-studio/guides/speech-profiles/#transcribe-replies-on-a-mac) configured. Replace the placeholder before starting.

```sh
export STUDIO_TTS_URL=apple
export STUDIO_STT_URL=apple
export STUDIO_ELEVENLABS_AGENT_ID=agent_example
export STUDIO_ELEVENLABS_AGENT_GREETING=1
.venv/bin/agent-studio serve ../booking-lab
```

Run `.venv/bin/agent-studio project` in another terminal. Expect **elevenlabs** in the audio targets. This check opens no conversation.

## Run and inspect

Choose a single scripted test with one attempt. In **Test setup → Target**, select your agent under the saved profile or choose **elevenlabs** for the server configuration. Check the speech profiles and run the test once.

For a saved account, read the exact key under `project.targets` and pass it to CLI, REST or MCP. For the server target, `.venv/bin/agent-studio run confirm --target elevenlabs --wait` runs the sample appointment question. Check the question and expected date first. An unrelated test agent can correctly fail this check.

Studio separates the greeting from graded turns. It transcribes received audio with your selected recognizer and ignores provider transcripts and response text. When an [audio chunk](https://elevenlabs.io/docs/eleven-agents/api-reference/eleven-agents/websocket.md) is marked unfinished, Studio sends silent input frames while waiting for a final chunk or a matching `agent_response_complete` event. If the agent omits the marker, a pause of about 800 ms can split a long answer. Use [local recording](/agent-studio/guides/connect/#review-call-audio) with fictional data to check what was heard. Audio marked as stale after an interruption is discarded. Checks requiring tool events can be inconclusive because the deployment controls its tools.

## Troubleshoot a failed call

- **Startup failed.** Check the ID and key permissions, the greeting setting and the audio formats. Both formats must be `pcm_16000`. The agent must start speaking within ten seconds when greeting is enabled. Only the standard `api.elevenlabs.io` endpoint is supported.
- **Call queued.** Studio stops on a [waiting status](https://elevenlabs.io/docs/eleven-agents/guides/call-queueing) so hold messages cannot count as answers. Check available agent capacity before retrying.
- **Call ended during a turn.** Check provider errors, timeouts and client tool requests. A client tool request or a request for MCP approval ends the session without executing or approving the tool. Check provider activity and charges before deciding to run again.
- **Wrong transcript.** Check the recording, speech language and recognizer. Rejudging reuses saved evidence. A fresh call incurs a new session.

The automated checks use a local WebSocket agent, synthetic PCM and a simulated signing response. A separate live check used a private test agent with no tools. Studio kept the greeting separate, recognized the spoken appointment time and passed the single-turn booking check. ElevenLabs confirmed the conversation ended. Live interruptions and longer conversations remain unverified.
