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

Use **livekit-sip** for a phone leg your test infrastructure already connected to the room. Studio joins as a second participant. By default, cancelling disconnects only Studio. You can [enable hangup on cancellation](#hang-up-a-dedicated-test-call-on-cancel) for a dedicated test room. **A billable call can stay active after Studio leaves.** Set a duration limit and keep an independent way to hang up. Use a dedicated test number and obtain all necessary permissions before transmitting or recording audio.

1. Prepare the private room, token and speech profiles above. Set `STUDIO_LIVEKIT_AGENT` to the exact SIP participant identity. Keep this room limited to the caller and the designated SIP participant.
2. On the trusted server, verify the destination and find the [LiveKit SIP participant attributes](https://docs.livekit.io/reference/telephony/sip-participant/). Supply `sip.callID` as `STUDIO_LIVEKIT_SIP_CALL_ID` in the Studio process environment. Do not use a phone number, carrier SID or `sip.callIDFull`. Keep this setting outside the project. To check the carrier too, [configure one carrier](#check-the-carrier-before-joining) before you start Studio.
3. Check the call is active. Select **livekit-sip** for one scenario with a single attempt, or run `.venv/bin/agent-studio run confirm --target livekit-sip --wait`. Set the greeting option only if the far end will speak after Studio subscribes. Audio before joining cannot be recovered.
4. Check the run mode is **telephony**. Verify hangup separately on the carrier side. Stop Studio and remove the call and carrier settings before returning to ordinary room tests.

The SIP setting replaces the normal **livekit** target. Studio requires the configured SIP participant to be present with the matching call ID and `active` status. A status or call ID change ends the attempt. Ordinary room mode rejects SIP participants. A second launch can send more audio to a still-active call after the first run ends. Keep the local server restricted to trusted clients.

LiveKit controls these attributes. Check the phone number, answered destination and any transfer legs against carrier records. An answered call can reach voicemail. If the test requires a human answer, confirm participation with the designated tester through a separate trusted channel.

Local tests on LiveKit Server 1.14.1 and the Python RTC SDK 1.4.0 used synthetic SIP participants and real WebRTC media. The worker received a complete reply and rejected a reply muted mid-sentence. The fixture used a local transcription stub. Setting the SIP attributes alone on a standard participant did not qualify it as a SIP participant. A separate [Twilio Elastic SIP test](#twilio-elastic-sip-termination) checked live hangup. Studio does not dial.

### Hang up a dedicated test call on Cancel

Enable this only for a **single-use room with a unique SIP participant identity**. Prevent other joins, transfers and reuse of either name until teardown finishes. LiveKit [removes a participant](https://docs.livekit.io/reference/other/roomservice-api/) by room and identity. The server cannot condition that operation on the call ID. A replacement between the check and removal could be disconnected. Leave this option off for shared rooms.

1. Keep the microphone token in `STUDIO_LIVEKIT_TOKEN`. Its `video` grant needs `roomJoin` and the exact room name. Omit admin rights.
2. On the trusted issuer, sign a **separate, short-lived token** with an expiry covering the test. Give it only the following grant, replacing the fictional room name. Omit other grants and metadata. If the issuer defaults publishing, data publishing or subscribing to true, set those flags to false.

   ```json
   {"video":{"room":"booking-test-001","roomAdmin":true}}
   ```

3. Inject that token into the Studio server as `STUDIO_LIVEKIT_SIP_HANGUP_TOKEN` using your secret manager. Keep the signing secret on the issuer. Restart Studio and look for **SIP hangup on cancel** in the **livekit-sip** version in `agent-studio project`. Every trusted local client that can cancel a run can trigger this action.
4. Choose **Cancel run** and **Cancel and hang up**, or use `agent-studio cancel RUN_ID`. The confirmation discloses hangup even while queued because the run can connect before you confirm. REST and MCP use the same operation. For a verified connection, Studio stops its audio, then checks that the only remaining participant matches the original session ID, identity, active SIP call ID and any required carrier attributes. It requests removal once and checks the room again.
5. Open the saved run or use `agent-studio show RUN_ID` once `busy` is false. `sip_disconnected: true` confirms the SIP participant left LiveKit. For [Twilio Elastic SIP](#twilio-elastic-sip-termination), also check the saved carrier result. **Check the carrier separately** for any unconfirmed call, transfers and billing. If the run warns that the call may still be active, check immediately and end it manually if needed. Inspect the room, credentials and token expiry before retrying. A missing or lost confirmation never triggers another removal.

If you cancel while Studio is leaving the room, it finishes disconnecting its audio before checking the SIP participant. A check can still pass on a reply saved before you cancelled. The execution stays **Cancelled** and a passing grade counts as incomplete for release verification.

Studio handles the call before discarding a pending recording. In a plaintext workspace, if Studio cannot delete a partial WAV, the attempt lists the file. Check the call first, then check workspace permissions and remove only that file. Studio will not serve it for playback.

Cancelling before the audio session is verified, ending and evaluating, normal completion, timeouts, service shutdown and cancelling a grade do not request removal. An empty manual conversation can be labelled cancelled even when you chose **End and evaluate**. After the test, unset the hangup token with the other call settings and restart Studio.

### Rehearse a local SIP bridge

To exercise the SIP gateway without a phone service, use **two disposable rooms**. The source room holds Studio and the outbound SIP participant. The answer room holds the inbound SIP participant and a test client that plays a recorded reply. Only the operator sets up the bridge.

1. Run [LiveKit Server, Redis and LiveKit SIP](https://docs.livekit.io/transport/self-hosting/sip-server/) in an isolated network with no external route, published ports, provider credentials or existing trunks. Use fresh test keys, a short call limit and fictional clips. Stop if the gateway can reach a carrier.
2. With the [SIP API](https://docs.livekit.io/reference/telephony/sip-api/), restrict an inbound trunk to loopback and one pair of test extensions. Route it directly to the answer room. Set the outbound trunk address to the gateway's loopback listener in the same network namespace. For [secure trunking](https://docs.livekit.io/telephony/features/secure-trunking/), use a certificate valid for that address, trust it only inside the test, select TLS and require SRTP.
3. Have the answer client publish an unmuted microphone and subscribe to the inbound SIP participant's microphone when it appears. Use `CreateSIPParticipant` in the source room with the local trunk and test extension. Wait for both legs to become active. Confirm the negotiated codec and media protection on both legs. Configure Studio as above with a participant token limited to the source room, the outbound participant identity and **that participant's** `sip.callID`. Omit carrier credentials.
4. First try a deliberately incorrect call ID in a disposable workspace. Expect an inconclusive error before synthesis. Restart Studio with the verified ID. Run one scripted turn with an **Agent says** check for “hear” and have the client respond “Can you hear me clearly?” Verify the caller audio at the far end and the citation to event 2 in Studio. If you enabled recording, restart Studio on the same workspace and rejudge. The recording and citation should survive without sending audio again.
5. Check for a still-active call after Studio leaves. End it from the operator side and confirm both legs closed. For the disconnect check, repeat step 3 with a fresh call and restart Studio with the new outbound `sip.callID`. Close the disposable answer room during the reply. Expect an inconclusive error with no graded reply. Always check both legs and remove the test rooms, trunks, rule and credentials, including after a failure.
6. For cancellation, start a fresh call per trial. Without a hangup token, cancel during a reply and expect a warning. End the call manually. Repeat with [hangup enabled](#hang-up-a-dedicated-test-call-on-cancel) and verify both rooms lose their SIP participants without operator action. Also cancel during the opening greeting and while waiting for a microphone turn. Check for a cancelled run, no pending recording and no partial reply graded.

A local exercise with LiveKit SIP 1.30.0 used PCMU, PCMA and G.722 over both UDP with RTP and TLS with SRTP. On-device speech recognition checked the received clips. All six complete replies passed. All six disconnects stopped before reply recognition. In three TLS trials without hangup permission, the operator had to end the calls after cancellation. With hangup enabled, cancellation closed both legs on the isolated TLS and SRTP bridge for all three codecs. This checks the bridge only. Verify carrier access and hangup separately.

## Check the carrier before joining

For an existing **livekit-sip** call, Studio can check a Programmable Voice or Telnyx call before joining. Twilio Elastic SIP exposes a trunk check before joining and a call record after hangup. Use a dedicated account with permission to read the designated call. Inject the settings for exactly one carrier into the Studio server environment through your secret manager. Keep all identifiers and keys out of project files, terminal history and screenshots. Keep HTTP transport debug logging off. A carrier can echo sensitive identifiers in response headers even when Studio rejects a redirect.

### Twilio

For Programmable Voice, leave `STUDIO_TWILIO_ELASTIC_TRUNK_SID` unset.

- Supply `STUDIO_TWILIO_ACCOUNT_SID` and `STUDIO_TWILIO_CALL_SID` for the active call. Both must also match [LiveKit’s Twilio attributes](https://docs.livekit.io/reference/telephony/sip-participant/) on the SIP participant.
- Supply `STUDIO_TWILIO_API_KEY_SID` and `STUDIO_TWILIO_API_KEY_SECRET` for a [Twilio API key](https://www.twilio.com/docs/usage/requests-to-twilio). Studio uses the standard US REST endpoint to [retrieve the call](https://www.twilio.com/docs/voice/api/call-resource) and requires status `in-progress`. Call records can lag.

### Twilio Elastic SIP termination

Use this mode only for an outbound call your infrastructure placed through an [Elastic SIP trunk](https://www.twilio.com/docs/sip-trunking/api/trunk-resource). [Twilio publishes the call record after hangup](https://help.twilio.com/articles/43051781532059-Elastic-SIP-Trunking-Calls-Not-Showing-as-In-Progress). A trunk lookup cannot prove that a call is active or reached the right destination.

1. Use a dedicated room. Independently verify the trunk, caller ID, destination and price. Set a maximum duration and keep a way to hang up outside Studio.
2. Set the four Twilio values above for that account and call, plus `STUDIO_TWILIO_ELASTIC_TRUNK_SID` for the exact trunk. Grant the key read access to the trunk and call record. Studio checks the trunk SID and owning account with Twilio before joining.
3. Check the active SIP participant. Studio requires the configured LiveKit call ID and `sip.twilio.callSid` during the test and before removal. In this mode alone, `sip.twilio.accountSid` can be absent. A conflicting account still stops the check.
4. Enable [hangup on cancel](#hang-up-a-dedicated-test-call-on-cancel) and cancel a connected run. Only after confirming an empty room does Studio fetch the call by SID. A missing record (HTTP 404) gets up to two retries within a five-second total timeout. Studio never repeats the removal.

`twilio_end_confirmed: true` means the record matched the account, call, trunk and outbound direction (`trunking-terminating`) with status `completed` and an end time. A false result means **check Twilio immediately**. The record may be late. An absent field gives no carrier confirmation. Check any other legs and final charges separately. The saved result contains no Twilio identifiers.

### Telnyx

- Supply `STUDIO_TELNYX_API_KEY`, `STUDIO_TELNYX_CALL_CONTROL_ID` and `STUDIO_TELNYX_CALL_LEG_ID` for the same call leg. Protect the control ID like a token. Studio checks both IDs and requires `is_alive` from the [Telnyx call status API](https://github.com/team-telnyx/telnyx-node/blob/master/src/resources/calls/calls.ts).
- Have trusted infrastructure set the SIP participant attribute `studio.telnyxCallLegId` to the verified leg ID before Studio joins. This is a custom attribute. Do not trust an external caller's unverified header or put the control ID into participant metadata. If your bridge cannot bind the leg, this check will not work.

### Verify the configuration

Restart Studio and run `.venv/bin/agent-studio project`. Look for **Twilio check**, **Twilio Elastic SIP trunk check** or **Telnyx check** in the version of **livekit-sip**. Listing targets makes no carrier request. Without carrier settings, Studio checks only the LiveKit call. Check the destination, billing limits and hangup plan independently before running the [single attempt](#test-an-active-sip-call).

Studio makes one call or trunk lookup before joining. An unavailable carrier, a timeout after five seconds or an unexpected response stops execution before opening the room. Check access, the call status and both sets of IDs before retrying. If the participant’s required attributes are missing or change, Studio stops the audio test. The initial lookup is a snapshot. It cannot track transfers or stop billing. Check the carrier dashboard after every test, even after an error.

On LiveKit Cloud, cancelling a three-second Elastic SIP call removed the participant. Twilio confirmed that leg ended before the operator deleted the room. The test checked hangup without sending a spoken turn. Programmable Voice and Telnyx checks still use simulated carrier responses with real WebRTC audio.
