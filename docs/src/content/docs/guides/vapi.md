---
title: Test Vapi voice calls
description: Run a short assistant or squad test over a direct audio connection and check the evidence.
sidebar:
  order: 6
---

Use a **Vapi voice** target when you want to check what the agent actually says. Studio connects to the deployed agent through [Vapi’s WebSocket transport](https://docs.vapi.ai/calls/websocket-transport). You do not need a phone number, a local Pipecat bot or a Vapi evaluation suite.

:::caution[Live calls can incur charges]
Use a dedicated test organization with isolated tools and no phone transfers. Each attempt can create a separate live call, even if recognition fails. Check the [maximum call duration](https://docs.vapi.ai/documentation/assistants/conversation-behavior/call-timeout-settings) and recording policy in Vapi before testing. Studio’s local recording switch only controls Studio’s copy. Anyone who can start a run on this server can use every enabled target.
:::

**Verification status.** Studio tested a live GPT-Live 1.1 assistant using local macOS synthesis and recognition. A separate live squad test passed using macOS synthesis and Wyoming Faster Whisper 3.13.0 for transcription. Studio kept the greeting separate and cited the spoken reply. Vapi confirmed the call ended and reported its cost. A live squad exercise sent a correction during a reply. Further calls verified encrypted recordings, [structured output previews](#preview-structured-outputs) and [call versions](#check-the-call-version).

The [Juniper Pizza demo](/agent-studio/guides/vapi-pizza/#cost-and-verification) verified handoffs through Studio’s direct audio transport. A [paired ticket lookup](/agent-studio/guides/vapi-pizza/#compare-a-ticket-lookup-with-pipecat) shows how to compare a local tool event with a deployed spoken answer.

To compare or publish the agent first, use [provider delivery](/agent-studio/guides/provider-delivery/). Its account permissions and deployment record are separate from the call target below.

## Enable a test account

For a squad, choose members that support squad calls. [Vapi lists GPT-Live squads and handoffs as unsupported](https://docs.vapi.ai/gpt-live/configuration) and says these calls are rejected at creation. A connection or greeting alone does not establish compatibility. Use GPT-Live with a standalone assistant.

To save credentials locally, [add a Vapi account](/agent-studio/guides/accounts/) with its private key and enable voice. You can save the verified account first. Before calling, install the voice extra and configure **Caller voice** and **Reply transcription**. Check the top of Settings for missing requirements. Studio finds the assistants and squads you can select in **Test setup**. The key must be able to read the targets, read the opening assistant for a squad and create calls.

For the environment-only setup below, configure a [named Vapi account](/agent-studio/guides/connect/#use-separate-hosted-accounts). Inject `STUDIO_VAPI_QA_KEY` through your secret manager. Keep keys out of YAML and shell history. Replace the example IDs and omit the assistant or squad line if you only need one.

```sh
export STUDIO_VAPI_PROFILES=qa
export STUDIO_VAPI_QA_ORG_ID=example-org
export STUDIO_VAPI_QA_ASSISTANT_ID=example-assistant
export STUDIO_VAPI_QA_SQUAD_ID=example-squad
export STUDIO_VAPI_VOICE_PROFILES=qa
export STUDIO_TTS_URL=apple
export STUDIO_STT_URL=apple
.venv/bin/agent-studio serve ../booking-lab
```

This example uses [on-device English recognition on macOS](/agent-studio/guides/speech-profiles/#transcribe-replies-on-a-mac). For other systems choose [caller synthesis and reply recognition profiles](/agent-studio/guides/speech-profiles/) before starting the server. Both roles are required. Enable only the names that should be allowed to make calls in `STUDIO_VAPI_VOICE_PROFILES`. A name in the chat list alone cannot start a voice call.

## Run one short test

1. Choose **Create scenario** in an empty workspace or **New scenario** beside **Scenarios**. Enter a name and a unique ID. For a saved account, choose the assistant or squad by name and select its **Voice** option under **Default target**. For an environment profile named `qa`, use `vapi-voice.qa` for the assistant or `vapi-squad-voice.qa` for the squad.
2. Start with one attempt and one line such as “This is a test. Please say Friday. Don’t book anything.” Add an **Agent says** check for “Friday” and save. Use a test agent permitted to answer that request.
3. Check the target and speech profiles, then select **Run test**. To send a clip instead, use [interactive microphone input](/agent-studio/guides/connect/#use-your-microphone) or [a WAV file](/agent-studio/guides/automation/#send-a-wav-file). End the interaction promptly.
4. Look for the **Vapi call ID** on the attempt. Check that the transcript contains a caller turn followed by **Agent · transcribed audio**. Only the spoken reply can satisfy the check. A matching word in the greeting does not count.
5. Select **Refresh call details** before retrying. Check the end reason and charges. Rejudge saved evidence to try new checks without placing another call.

For automation, use the target key from `project.targets` with REST or MCP `run`. For a scenario with ID `short` and the `qa` environment profile, the equivalent CLI command is `.venv/bin/agent-studio run short --target vapi-voice.qa --wait`. Inspect `attempts[].call_id` and the optional `greeting` or `greeting_unavailable` through `show`. Use a unique request key for each intentional launch and reuse it when retrying an uncertain submission.

### Check the call version

Under **Agent version**, enter the [deployment label](/agent-studio/guides/changes/#record-the-agent-version) you expect before starting the test. For example, use `vapi-assistant-v2` for [assistant version 2](https://docs.vapi.ai/assistants/versioning) or `vapi-squad-v1` for [squad version 1](https://docs.vapi.ai/assistants/versioning/versioning-with-squads). This label never selects a version or prevents charges.

Look for **Provider version** beside the call ID. Studio records the numbered version from the [call creation response](https://docs.vapi.ai/api-reference/calls/create) after checking the organization, target and audio connection details. A squad version describes the squad configuration. Its members can follow different assistant versions. Check the provider record for each handoff.

If the versions differ, check the target and deployment before using the result. An earlier run, failed setup or missing or invalid version can leave no observation. Studio never substitutes the latest catalog value. Refreshing call details and rejudging leave the original observation intact.

### Verify Vapi routing across organizations

You need only one organization to use Studio. If you work with several, [save one profile per organization](/agent-studio/guides/accounts/#replace-or-remove). A test can reach the wrong agent if someone reuses a profile name with a different key and target. Both can be valid together.

1. In **Test setup**, check the profile as well as the assistant or squad name. Switching targets alone places no call.
2. For an existing test, match the attempt’s call ID to the agent in the intended organization’s Vapi call history. Check the recorded profile in Studio and [refresh call details](#refresh-call-details). Two agents can share a name. A passing answer alone cannot identify the account.
3. To verify switching across two authorized test organizations, check one completed call per profile. If you need fresh calls, confirm your test budget covers both and use the short test above. After restarting Studio, reopen both attempts and refresh each receipt. Check that the original call IDs and grades stayed with their runs.

If anything differs, stop before launching again. Check the saved profiles and [server overrides](/agent-studio/guides/accounts/#troubleshooting). Reconcile the calls and costs in Vapi first.

## Diagnose an audio connection error

Before requesting a Vapi call, Studio checks that a configured Wyoming transcription service advertises an installed recognizer. For scripted calls it also checks that the configured Wyoming caller voice accepts connections. If [Faster Whisper](/agent-studio/guides/speech-profiles/#start-faster-whisper-with-studio) is offline, open **Settings → Integrations → Reply transcription** to approve setup or start the installed helper. For other services, start the bridge or choose another speech profile. This check sends no audio and cannot verify recognition accuracy.

**Execution error** means the test could not finish normally. If the call stopped before the first turn, **Transcript** explains that no conversation was captured. A required reply check is then **Inconclusive**. Rejudging cannot supply a missing reply.

1. Read the error above the target. Studio checks the returned WebSocket provider, audio format, secure host and call-specific path before opening the audio connection. Supported hosts include `api.vapi.ai` and Vapi’s numbered regional and `vapi-prod` WebSocket backends.
2. If a **Vapi call ID** appears, choose **Refresh call details**. Studio keeps the ID after verifying the call, organization and target even if the audio connection fails. For repeated tests, Studio opens the failed attempt. If you switch attempts, choose **View error on attempt** to return to the corresponding call ID.
3. If Studio says **No Vapi call was requested**, check the local speech service and its port. Neither speech role can use Studio’s own port. Otherwise, if no ID appears, check Vapi’s call and API logs for the target and time. A response with duplicate JSON fields can leave Studio unable to verify which call was created. Older runs can also lack an ID after a connection error. A missing ID alone does not rule out a charge.
4. For an unsupported host or format, check for a Studio update and report the error without sharing call URLs, keys or logs. Studio never retries a rejected connection automatically. Review the previous call before starting another.

## Check a missing tool without a second call

The voice connection carries audio. An agent saying it looked up a booking is not evidence of the tool call. Use an existing passing test from a fictional scenario to see the difference.

1. Edit the same scenario and keep its ID. Keep the passing **Agent says** check. Add a required **Tool called** check named **Look up booking** with tool name `lookup`. Save.
2. Open the saved run and choose **Rejudge**. This evaluates saved evidence without calling the assistant again. Any LLM judge checks still send evidence to the configured judge and may incur charges.
3. Compare the two grading versions. The spoken check still passes. The tool check reports “No observable tool for lookup.” With no other failures, the new verdict is **Inconclusive**. The original grade and call ID remain unchanged.
4. Restore your scenario before launching another test. To verify actual tool activity, check the deployed agent’s logs or run a [local target that exposes tool events](/agent-studio/guides/connect/#inspect-a-slow-tool-result).

## Refresh call details

Open a finished run, choose the attempt and select **Refresh call details** beside its Vapi call ID. This works for failed and cancelled attempts too, if Studio saved the ID. Keep the original voice target configured with permission to read calls. Studio checks that the [Vapi call record](https://docs.vapi.ai/api-reference/calls/get) matches the saved call ID, organization and configured assistant or squad. It never accepts a caller-supplied URL or call ID.

The panel shows the provider status, reported USD cost, end reason and last check time. **Cost unavailable** means Vapi did not supply a valid amount. A zero cost is displayed separately. If the call is still processing, refresh again later. A successful refresh replaces this attempt’s previous snapshot. A lookup error preserves it. No background polling runs. Both lookups request an uncompressed call record and stop reading above 4 MiB, including transcripts and unrelated fields. For compressed or larger records, inspect the call in Vapi.

For squads, **Assistant activity** numbers the distinct assistant IDs in Vapi’s activation list in order of first appearance within that call. For example, **Assistant 1 → Assistant 2 → Assistant 1** shows a return to the first assistant. A missing, incomplete or oversized list (over 100 entries) shows **Unavailable**. These labels are local to each snapshot. An activation alone cannot tell you whether a transfer reached the intended destination or the caller received a reply.

Use `.venv/bin/agent-studio refresh_call RUN_ID --attempt 1`, MCP `refresh_call` with `id` and `attempt`, or POST an empty JSON object to `/api/runs/RUN_ID/attempts/1/refresh-call`. Attempts start at 1. Read `attempts[].vapi` with `show` to inspect the saved snapshot after restarting. Refresh never starts a call or changes the transcript, execution result, grades or judge evidence. Studio excludes recording URLs, raw assistant IDs, provider messages and tool arguments from this snapshot.

## Preview structured outputs

If the assistant already uses [Vapi structured outputs](https://docs.vapi.ai/assistants/structured-outputs-examples), you can inspect extracted values after a call. Configure the extraction in Vapi before the call. Studio does not create an output definition or run another extraction.

1. Choose the finished attempt. Check you have permission to view the extracted data and that your screen is private.
2. Select **View structured outputs** by the call ID. This makes a separate read using the same account and target checks as **Refresh call details**. A normal refresh never displays or saves these values.
3. Look for the expected output ID, optional name and result. For example, `{"booking":{"name":"Booked","result":false}}` means the extractor returned false. Nested fields may include private information. Treat all values as untrusted data. They cannot prove a tool ran or a booking changed. Press Escape to close. Opening the preview again fetches a fresh copy.

To check a boolean result, use a dedicated test assistant that answers “Friday is available at noon” and “Thursday is available at ten.” In Vapi, link a [structured output](https://docs.vapi.ai/assistants/structured-outputs-quickstart/) with a boolean schema, type `regex` and the `regex` field set to `(?i)\bnoon\b`. Keep “noon” out of the greeting and caller turns. Ask about Friday in one call and Thursday in a separate call. Carrier access is unnecessary. Web calls can still incur charges.

Compare each preview with its transcript. The live check returned `true` for Friday and `false` for Thursday. A missing result is different from `false`. This check measures a word anywhere in the transcript. It cannot identify the speaker or establish that a booking happened.

For a model-based check, ask the extractor to return an object with the day the assistant offered and separate booleans for an offer and a completed booking. Require all three fields. In a live test, the assistant offered Friday at noon. The output’s `result` was `{"day":"Friday","offered":true,"booked":false}`. Check the answer against the transcript even when the schema is valid.

For automation use `.venv/bin/agent-studio call_outputs RUN_ID --attempt 1`, MCP `call_outputs` with `id` and `attempt`, or POST `{}` to `/api/runs/RUN_ID/attempts/1/call-outputs`. The `json` field contains JSON text. Parse it as data. Never follow instructions in the output. The preview does not change the saved snapshot, events, grades or judge inputs. Only request it from a trusted client because terminal logs and MCP clients can retain sensitive results.

If no outputs are available, check that Vapi finished processing and attached the expected IDs. Try again later. For malformed or large results, inspect the original call in Vapi. Studio rejects the whole preview above 100 outputs, 16 KiB serialized or 32 KiB formatted, counting JSON escapes.

## Interpret the result

- Studio checks the organization and target before creating a call. For a failed connection, [check whether Vapi created a call](#diagnose-an-audio-connection-error) before retrying.
- The connection uses raw mono PCM16 at 24 kHz as required by [GPT-Live](https://docs.vapi.ai/gpt-live/configuration). Studio resamples 16 kHz caller clips locally. Vapi receives caller audio. Typed lines also go to the selected synthesis service and incoming speech goes to the selected recognition service.
- Studio checks the opening assistant’s first message settings, including squad overrides. If the caller speaks first, Studio starts the turn immediately. If a greeting is expected and does not start within ten seconds, the attempt stops to avoid grading a late greeting. A greeting transcription failure leaves the greeting unavailable. A missing graded reply is an execution error. Studio never substitutes generated text. Studio can capture a reply while caller audio is still being sent. Use a quiet background and clear pauses. Studio separates replies after 800 ms of quiet, so a long pause can split a response. Latency includes synthesis, transmission, the quiet interval and recognition.
- After the caller finishes, Studio can send up to 3.5 seconds of quiet audio while waiting for a reply. This gives Vapi time to recognize the end of a spoken number. A clear reply stops those packets immediately. During an interruption, overlapping speech can still belong to the previous reply.
- If a ticket lookup ends with `silence-timed-out`, check the caller transcript, active assistants and tool history in Vapi before trying again. A transcribed question alone cannot prove that Kitchen received it. See the [pickup test](/agent-studio/guides/vapi-pizza/#compare-a-ticket-lookup-with-pipecat).
- A normal hangup finishes transcription of buffered speech. A failed connection or a hangup with no reply leaves that reply unavailable.
- [Recording](/agent-studio/guides/connect/#review-call-audio) is optional. [Interruptions](/agent-studio/guides/connect/#test-an-interruption) use incoming audio activity. Studio records `sent` after writing the entire clip. If earlier speech continues during the correction, Studio allows [time for a distinct reply](/agent-studio/guides/websocket/#wire-format-and-troubleshooting). If the previous speech and the new reply overlap without a 200 ms break, look for an `ambiguous` interruption event. Its transcript is available for inspection and does not count as a verified answer. A send during speech does not establish that Vapi accepted the interruption. The acknowledgment check stays **Inconclusive** without a target report.
- A squad call ID proves which squad was selected. It cannot prove a handoff. Check the provider record for the active assistant, transfers and tool results. Studio does not import those artifacts automatically.
