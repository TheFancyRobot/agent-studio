---
title: Connect a PCM WebSocket
description: Test a voice server that receives and returns raw audio with a configurable sample rate.
sidebar:
  order: 7
---

Choose **websocket** for a server that accepts a direct connection and exchanges binary audio in both directions. Studio grades speech using your selected recognizer. For a Pipecat eval server use [Pipecat](/agent-studio/guides/connect/) instead. For Vapi use [Vapi voice](/agent-studio/guides/vapi/) to create and track a provider call.

## Connect your agent

Install the voice extra with `uv sync --locked --extra voice`. Start your agent and check its path, sample rate and who speaks first. Stop Studio, then configure [synthesis and recognition](/agent-studio/guides/speech-profiles/) in the server shell. Both roles are required, even if you plan to use a microphone.

This example assumes a caller-first server on port 9000, the sample workspace and on-device macOS speech. Replace the first two settings with your speech profiles on other systems.

```sh
export STUDIO_TTS_URL=apple
export STUDIO_STT_URL=apple
export STUDIO_WEBSOCKET_URL=ws://127.0.0.1:9000/audio
export STUDIO_WEBSOCKET_RATE=16000
export STUDIO_WEBSOCKET_GREETING=0
.venv/bin/agent-studio serve ../booking-lab
```

Use `wss://` off loopback. If your server uses bearer authentication, inject `STUDIO_WEBSOCKET_KEY` from a secret manager. Studio sends it in the Authorization header on connection. Redirects, credentials in the URL, queries and fragments are unsupported. The scenario selects a target by name. Only the operator can configure the endpoint.

:::caution[Check the destination before running]
Anyone with access to Studio can use this target. Each attempt opens a new connection. The agent controls its own tools, billing and recording. Choose a test agent with isolated integrations. Caller text goes to synthesis, caller audio goes to the agent and reply audio goes to recognition.
:::

## Start a local echo server

For the [caller profile exercise](/agent-studio/guides/write-a-test/#check-a-caller-profile-over-audio), install the voice extra above. In a separate terminal at the repository root, run this example. Use short fictional phrases on a private machine. The server listens only on loopback, accepts connections without a key and prints one line per incoming phrase. Keep it running throughout the exercise.

```sh
.venv/bin/python - <<'PY'
import asyncio
from websockets.asyncio.server import serve

async def echo(socket):
    audio = bytearray()
    async for packet in socket:
        if not isinstance(packet, bytes) or not packet or len(packet) % 2:
            return
        if not audio:
            if not any(packet):
                continue
            print("Turn received", flush=True)
        audio.extend(packet)
        if len(audio) > 320000:
            return
        if audio.endswith(bytes(16000)):
            for offset in range(0, len(audio), 640):
                await socket.send(bytes(audio[offset:offset + 640]))
                await asyncio.sleep(0.02)
            audio.clear()

async def main():
    async with serve(echo, "127.0.0.1", 9000, origins=[None], max_size=640):
        print("Echo ready", flush=True)
        await asyncio.Future()

asyncio.run(main())
PY
```

Wait for **Echo ready**. In the Studio terminal, unset `STUDIO_WEBSOCKET_KEY` and use the [caller-first settings](#connect-your-agent) above. Choose **websocket** at 16 kHz in scripted mode. The example treats half a second of zero samples as a turn boundary. A long pause can split a phrase. A buffer over ten seconds closes the connection. If the port is busy, stop and check what is listening before starting Studio. Press **Ctrl+C** in the echo terminal when done.

## Verify one turn

1. Select **websocket** and confirm the displayed rate and speaker order. Set `STUDIO_WEBSOCKET_GREETING=1` and restart Studio if the agent speaks first. Studio waits up to ten seconds for the greeting to begin and excludes it from grades.
2. Use a short fictional request. For the sample workspace, run **Confirm an existing booking** once. From another terminal you can use `.venv/bin/agent-studio run confirm --target websocket --wait`. Use the same target in REST and MCP.
3. Check the transcript against [recorded audio](/agent-studio/guides/connect/#review-call-audio) if you enabled recording. The agent's own text transcript cannot satisfy a check. A successful exchange can still fail the scenario.
4. Inspect interruptions separately. Studio can send a correction while the agent speaks. The raw audio cannot confirm that the agent detected the interruption or executed a tool. Required checks without evidence are inconclusive unless a failure takes precedence.

## Wire format and troubleshooting

- Use the same rate in both directions. Choose 8000, 16000 (default), 24000 or 48000 Hz. Send mono signed 16-bit little-endian PCM in binary messages of at most 64,000 bytes each. Omit WAV headers. There is no setup message or codec negotiation.
- The **websocket** target sends roughly 20 ms per packet and up to 1.2 seconds of trailing silence. [Direct Vapi calls](/agent-studio/guides/vapi/) allow up to 3.5 seconds. Studio starts collecting the reply when it sends the first caller packet. Avoid idle prompts during caller speech because raw audio has no turn identifiers. Stream speech at playback speed. Studio uses about 800 ms of quiet to end a reply. Long pauses can split a turn. A response must complete within 60 seconds.
- After an [interruption](/agent-studio/guides/connect/#test-an-interruption), the end of the previous reply can arrive during the correction. If speech overlaps, Studio sends trailing silence and waits for a distinct reply. If the overlap ends with the correction and the connection stays quiet, Studio waits about two seconds on **websocket** or 4.3 seconds on direct Vapi calls. Continuing speech can extend the wait up to the 60-second reply deadline. Leave a break of at least 200 ms between replies. Studio excludes unresolved overlap from grading.
- A higher or lower pitch than expected typically means a rate mismatch. For a timeout, check speaker order, path, speech detection and authentication. A server requiring JSON-wrapped audio, a custom handshake or continuous silence needs its own adapter.
- Text messages must be JSON objects. Studio recognizes an `error` type as a failure and `end-call` or `hangup` as termination. Other types are ignored.


## Test a caller audio condition on loopback

Set up the local raw WebSocket bot and speech profiles above. Add this field to a scenario in **Edit → Project YAML**.

```yaml
acoustics:
  fixture: noise
  version: pcm-v1
  seed: 19
```

Studio adds bounded noise after synthesis and resampling. The same input PCM, rate and seed reproduce the changed samples. A synthesizer may produce different input audio across runs.

After saving each change, select the local **websocket** target in **Scripted** mode and check the speech profiles. Keep the profiles and rate fixed. To compare recordings, enable **Save call audio** before each run.

1. Use two short fictional turns with a check for each reply. For a clean reference, set `fixture: quiet`, remove the `seed` line and run the test.
2. Run the same turns with the noise example above. Look for **noise · pcm-v1 · seed 19** on the saved run. To try the voice-band filter, set `fixture: narrowband`, remove the seed and run again. To isolate the effect, each run needs identical synthesized samples for each line.
3. If you recorded the calls, play each recording from the start to hear the caller. Then select a check and [seek to its cited reply](/agent-studio/guides/connect/#seek-to-a-reply-in-saved-call-audio) to hear the echo. If you cannot confirm matching input, synthesis could explain differences between recordings. Use the [fixed input check](#compare-received-packets-with-the-recording) below.

This pilot works with the raw WebSocket adapter on a loopback host. Studio rejects interactive mode and other targets before starting the run. Remove `acoustics` to return to ordinary caller audio. Scripted interruptions use the same fixture. Studio applies the effect only to caller audio. An echo server sends that changed audio back to you.

Studio retains a completed reply when a peer closes the socket while Studio is sending trailing silence. A close before speech or before a provider’s required completion marker still reports an execution error.

### Compare received packets with the recording

From the repository root with the voice extra installed, run this check. It starts its own loopback server and uses a fixed clip without speech services.

```sh
.venv/bin/python -m pytest -q tests/test_pcm.py::test_pcm_rate_and_recording
```

Expect nine passes. The server captures five 20 ms caller packets per test and sends a distinct reply. At 8, 16, 24 and 48 kHz the test compares the received samples with the expected audio after resampling and any selected effect. It opens the saved WAV and checks that those packets appear byte for byte in order before the reply. Only silent padding may fill gaps. A failure in the first comparison points to the outgoing audio. A failure in the second points to the recording.
