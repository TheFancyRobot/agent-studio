---
title: Test a LiveKit room
description: Join a private room as a test caller, check a specific agent's microphone and diagnose incomplete audio.
sidebar:
  order: 10
---

Select **livekit** when the agent you want to test joins a LiveKit room and publishes its reply as microphone audio. Studio joins as another participant. It can run a scripted or simulated caller, send a microphone clip and [test an interruption](#interrupt-a-livekit-reply). It grades the audio your recognition profile heard. Room text, data messages and private tool execution are outside this test.

:::caution[Use a dedicated test room]
A test can send audio to a remote service, trigger the agent's tools and incur charges. Use fictional data and disable real actions on the agent. Restrict who can join or record the room on the server. Studio cannot detect hidden participants or control server recordings. Every client with access to this Studio instance can use an enabled target.
:::

## Prepare two participants

1. Prepare a private room on your [local server](https://docs.livekit.io/transport/self-hosting/local/) or a trusted LiveKit deployment. Start your agent or configure its dispatch on the server. Find its **participant identity**, which can differ from the display name and dispatch name.
2. Use your own backend to issue a [short-lived participant token](https://docs.livekit.io/home/get-started/authentication/) for Studio. Give it a **different identity**, permission to join only this room, subscribe to audio and publish microphone audio. Disable data publishing and omit administrative grants. Keep the API secret on your token issuer.
3. Inject the token as `STUDIO_LIVEKIT_TOKEN` into the Studio server environment with your secret manager. Keep it out of Git, project files, URLs and shell history. Use a separate caller identity per Studio process. Before connecting, Studio checks that the token names a caller distinct from the configured agent. Reusing another participant's identity can disconnect that participant. Only LiveKit authenticates the token.
4. Install both extras and configure [caller synthesis and reply recognition](/agent-studio/guides/speech-profiles/). For example, on a Mac with a configured system voice and on-device recognition, replace the identity and server below with your own.

```sh
uv sync --locked --extra voice --extra livekit
export STUDIO_LIVEKIT_URL=ws://127.0.0.1:7880
export STUDIO_LIVEKIT_AGENT=booking-agent
export STUDIO_TTS_URL=apple
export STUDIO_STT_URL=apple
.venv/bin/agent-studio serve ../booking-lab
```

Use a `wss://` server origin for a remote deployment. Plain `ws://` is limited to loopback. If the agent speaks first, set `STUDIO_LIVEKIT_GREETING=1` before starting Studio. Arrange for the agent to greet after Studio subscribes. Audio sent earlier can be lost.

## Verify the exchange

Check that **livekit** appears in `.venv/bin/agent-studio project` from a second terminal. This checks configuration only. Open **Confirm an existing booking**, select **livekit**, review the expected answer and run a single attempt. The equivalent CLI command is `.venv/bin/agent-studio run confirm --target livekit --wait`. Use the same target ID over REST or MCP.

Inspect the greeting separately from the scored reply. Compare the transcript with the [recording](/agent-studio/guides/connect/#review-call-audio) if you enabled it. Studio uses mono 16 kHz PCM at its audio boundary. WebRTC can change the sound. A quiet interval of about 800 ms ends a reply, so a long pause can split an answer. Overlapping audio can make an interruption inconclusive.

## Interrupt a LiveKit reply

1. Choose **Edit** and keep **Default target** set to **livekit**. Use two scripted caller turns. For example, ask “Please list the available times on Thursday” and then say “Sorry, I meant Friday.”
2. Enable **Interrupt the agent**. Choose **Turn 2** and set **Delay (ms)** to **250**. Studio starts the delay when it detects incoming speech from the selected participant.
3. Add an **Agent says** check for “Friday” on turn 2. Save and run one **Scripted** attempt with **livekit** selected.
4. Inspect the interruption event and the second reply together. **Sent** means Studio sent the correction during locally detected speech. Check the transcript and, if enabled, listen to the recording to verify the agent answered for Friday.

A **missed** window means the correction went out as a regular turn. Use a shorter delay or ask for a longer list. If the two replies overlap without a clear break, Studio labels the result **ambiguous** and excludes that transcript from grading. LiveKit provides local overlap evidence only. A **Target reports interruption** check stays **Inconclusive** because this target does not send an interruption acknowledgement.

## Troubleshoot a missing reply

- **Startup fails.** Check token expiry, server origin, room grants and the exact identity. The agent must publish one unmuted microphone track and subscribe to Studio's caller track within 20 seconds. Check WebRTC connectivity as well as the signaling port.
- **Room changed.** An extra visible participant, a muted or removed microphone, a lost audio subscription or a reconnection ends the attempt. Keep the agent microphone unmuted even during pauses. Studio can confirm an initial subscription to the caller track. It cannot prove the agent heard every frame. Check the server logs and prepare a fresh room before retrying.
- **A later run is waiting or fails.** Studio serializes this target within one workspace because joining twice with the same caller identity can evict the first connection. Each attempt rejoins the configured room. Reset agent state between calls and refresh the token on the Studio server before it expires. Restart Studio after changing settings.

Two synthetic participants have exchanged audio on a local LiveKit server. Hosted dispatch and speech recognition accuracy need separate verification.

## Test an active SIP call

Use **livekit-sip** for a phone leg your own test infrastructure already connected to the room. Studio has no controls for dialing, answering, transferring or hanging up a carrier call. Configure a duration limit and a reliable hangup on the system controlling the call. **Leaving the room or cancelling the test may leave a billable call running.** Use a dedicated test number and obtain all necessary permissions before transmitting or recording audio.

1. Prepare the private room, token and speech profiles above. Set `STUDIO_LIVEKIT_AGENT` to the exact SIP participant identity. Keep this room limited to the caller and the designated SIP participant.
2. On the trusted server, verify the destination and find the [LiveKit SIP participant attributes](https://docs.livekit.io/reference/telephony/sip-participant/). Supply `sip.callID` as `STUDIO_LIVEKIT_SIP_CALL_ID` in the Studio process environment. Do not use a phone number, carrier SID or `sip.callIDFull`. Keep this setting outside the project. To check the carrier too, [configure one carrier](#check-the-carrier-before-joining) before you start Studio.
3. Check the call is active. Select **livekit-sip** for one scenario with a single attempt, or run `.venv/bin/agent-studio run confirm --target livekit-sip --wait`. Set the greeting option only if the far end will speak after Studio subscribes. Audio before joining cannot be recovered.
4. Check the run mode is **telephony**. Verify hangup separately on the carrier side. Stop Studio and remove the call and carrier settings before returning to ordinary room tests.

The SIP setting replaces the normal **livekit** target. Studio requires the configured SIP participant to be present with the matching call ID and `active` status. A status or call ID change ends the attempt. Ordinary room mode rejects SIP participants. A second launch can send more audio to a still-active call after the first run ends. Keep the local server restricted to trusted clients.

LiveKit controls these attributes. Check the phone number, answered destination and any transfer legs against carrier records. An answered call can reach voicemail. If the test requires a human answer, confirm participation with the designated tester through a separate trusted channel.

Local tests on LiveKit Server 1.14.1 and the Python RTC SDK 1.4.0 used synthetic SIP participants and real WebRTC media. The worker received a complete reply and rejected a reply muted mid-sentence. The fixture used a local transcription stub. Setting the SIP attributes alone on a standard participant did not qualify it as a SIP participant. Direct dialing and live phone verification remain open.

## Check the carrier before joining

Add this optional check to **livekit-sip** to catch stale or mismatched test calls before sending audio. Use a dedicated account with permission to read the designated call. Inject the settings for exactly one carrier into the Studio server environment through your secret manager. Keep all identifiers and keys out of project files, terminal history and screenshots. Keep HTTP transport debug logging off. A carrier can echo sensitive identifiers in response headers even when Studio rejects a redirect.

### Twilio

- Supply `STUDIO_TWILIO_ACCOUNT_SID` and `STUDIO_TWILIO_CALL_SID` for the active call. Both must also match [LiveKit’s Twilio attributes](https://docs.livekit.io/reference/telephony/sip-participant/) on the SIP participant.
- Supply `STUDIO_TWILIO_API_KEY_SID` and `STUDIO_TWILIO_API_KEY_SECRET` for a [Twilio API key](https://www.twilio.com/docs/usage/requests-to-twilio). Studio uses the standard US REST endpoint to [retrieve the call](https://www.twilio.com/docs/voice/api/call-resource) and requires status `in-progress`. Call records can lag.

### Telnyx

- Supply `STUDIO_TELNYX_API_KEY`, `STUDIO_TELNYX_CALL_CONTROL_ID` and `STUDIO_TELNYX_CALL_LEG_ID` for the same call leg. Protect the control ID like a token. Studio checks both IDs and requires `is_alive` from the [Telnyx call status API](https://github.com/team-telnyx/telnyx-node/blob/master/src/resources/calls/calls.ts).
- Have trusted infrastructure set the SIP participant attribute `studio.telnyxCallLegId` to the verified leg ID before Studio joins. This is a custom attribute. Do not trust an external caller's unverified header or put the control ID into participant metadata. If your bridge cannot bind the leg, this check will not work.

### Verify the configuration

Restart Studio and run `.venv/bin/agent-studio project`. Look for **Twilio check** or **Telnyx check** in the version of **livekit-sip**. Listing targets makes no carrier request. Without carrier settings, Studio checks only the LiveKit call. Check the destination, billing limits and hangup plan independently before running the [single attempt](#test-an-active-sip-call).

Studio makes one status request before joining. An unavailable carrier, a timeout after five seconds or an unexpected response stops execution before opening the room. Check access, the call status and both sets of IDs before retrying. If the participant’s required attributes are missing or change, Studio stops the audio test. The carrier check is a snapshot. It does not verify a transfer, poll for hangup or stop billing. Check the carrier dashboard after every test, even after an error.

Local verification used simulated carrier responses and participant attributes with real WebRTC audio. Live carrier validation remains open.
