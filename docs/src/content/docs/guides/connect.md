---
title: Connect an agent or judge
description: Configure Pipecat, hosted chat adapters, local models and spoken input.
sidebar:
  order: 3
---

For Vapi, Retell, ElevenLabs Agents or OpenAI Realtime, [save an account in Settings → Integrations](/agent-studio/guides/accounts/) and choose the discovered target in **Test setup**. For environment configuration, stop Studio. Set variables in the shell that starts the server, then restart it. No configuration is read from test YAML for URLs, plugins or credentials. Use a secret manager to inject keys. WebSocket transports require WSS off loopback. [Custom model and speech endpoints](/agent-studio/guides/settings/#connect-an-openai-compatible-endpoint) accept HTTP and HTTPS. On a shared machine, other local users may access the Studio service.

:::caution[External actions]
Use a test agent with isolated tools and test accounts. Only the built-in demos guarantee simulated scheduling. Provider agents and Pipecat bots control their own handlers. A text request can still spend money, send a message or update a record. Cancel stops Studio's job and cannot undo existing requests.
:::

For a phone leg already in a room, [check an active SIP call](/agent-studio/guides/livekit/#test-an-active-sip-call). To test an agent inside a room, [join LiveKit as a caller](/agent-studio/guides/livekit/). For a caller-first speech model, [test an OpenAI Realtime session](/agent-studio/guides/realtime/). For a deployed ElevenLabs agent, [connect an account or use an agent ID](/agent-studio/guides/elevenlabs/). For an existing Deepgram Settings message, [test the Voice Agent](/agent-studio/guides/deepgram/). For a server that exchanges binary audio directly, [connect a PCM WebSocket](/agent-studio/guides/websocket/). Choose **pipecat** for the Pipecat eval protocol.

## Local inference

Use a model you already serve. In [Settings](/agent-studio/guides/settings/#try-a-local-model), choose from the models listed by your local endpoint. The following environment example assumes a compatible server and an installed model with this exact ID. See [inference providers](/agent-studio/guides/inference/) for the preset options.

```sh
export STUDIO_JUDGE_URL=http://127.0.0.1:11434/v1
export STUDIO_JUDGE_MODEL=qwen2.5:7b
.venv/bin/agent-studio serve ../booking-lab
```

Choose **Edit**, **Add check**, then **LLM judge**. Name the check and enter “The tool must save the day the caller requested.” Save and run. Inspect the citations, including the caller's request. A judge may be wrong. Prefer exact argument checks for structured values.

Configure each role independently. Use `STUDIO_<ROLE>_URL`, `STUDIO_<ROLE>_MODEL` and, if required, `STUDIO_<ROLE>_KEY`. For the compatible server above, Studio appends `/chat/completions` and sends temperature zero and a 512-token output limit. The [OpenAI and Anthropic presets](/agent-studio/guides/inference/#use-a-hosted-judge-with-a-local-target) leave sampling at the provider default. Anthropic uses `/messages`.

| Role | When called | What leaves Studio |
| --- | --- | --- |
| TARGET | Target is **chat** | Caller and assistant history |
| CALLER | Scenario has a persona and scripted turns are exhausted | Persona and recorded events, including tool data |
| JUDGE | A judge check runs or is rejudged | Criterion and scoped events, including tool data |

The judge needs JSON object mode. Missing models, invalid output and nonexistent event references produce **Inconclusive**. If privacy matters, verify where the model endpoint actually executes. There is no automatic cloud fallback.

## Pipecat

Install the voice extra. Start your bot with Pipecat’s FastAPI eval transport on a private endpoint. Set `STUDIO_PIPECAT_URL` to the exact WebSocket URL, for example `ws://127.0.0.1:8766`. Choose **pipecat**. The client negotiates a text session, requests tool arguments and collects reply segments. Before sending input it discards queued bot output. It waits for reported tool calls to finish and uses an 800 ms quiet interval following a reply to separate turns. Missing tool reports cannot prove a tool was skipped. A late greeting or an unreported pause longer than this interval can affect attribution. If a reported tool never sends its stop event, the turn can reach its 60-second response limit. For a **TimeoutError**, inspect the last tool event and look for a matching completion in the target logs. Other voice operations can also time out. A missing result does not prove the tool took no action. Check before retrying.

For **pipecat-audio**, configure caller synthesis and enable audio input on the bot. The bot receives audio. The reply used for checks is generated text. This mode cannot establish what a caller heard.

- On macOS set `STUDIO_TTS_URL=apple`. Optionally set `STUDIO_TTS_VOICE` to an installed voice listed by `say -v '?'`. Studio creates a temporary 16 kHz WAV.
- For [Wyoming speech servers](/agent-studio/guides/speech-profiles/#use-local-wyoming-services), set `STUDIO_TTS_URL` to a loopback address such as `wyoming://127.0.0.1:10200`. Optionally set `STUDIO_TTS_VOICE`.
- For [Deepgram or ElevenLabs synthesis](/agent-studio/guides/speech-profiles/#use-a-hosted-caller-voice), configure a hosted profile. This sends caller text to a paid service.
- For compatible speech services set `STUDIO_TTS_URL` to the API base, plus `STUDIO_TTS_MODEL` and `STUDIO_TTS_VOICE`. Use `STUDIO_TTS_KEY` if needed. The endpoint must return WAV from `/audio/speech`.

To switch voices or recognition models between tests, [configure named speech profiles](/agent-studio/guides/speech-profiles/).

If the test times out, check that the bot accepts the eval handshake and sends LLM start, text and stop events. A generic WebSocket server may use a different protocol.

### Inspect a slow tool result

By default Studio asks Pipecat for tool arguments only. An argument shows what the agent requested. To check what the tool returned, enable result capture on the server for a trusted test bot. This requests **all** tool results for Pipecat text, audio and speech sessions. They can appear in history, CLI output, REST and MCP responses, simulated caller prompts and judge requests. Review [what leaves the machine](/agent-studio/reference/threat-model/) first. Use fictional data.

1. Start the [local booking example](/agent-studio/guides/local-verification/#prepare-the-test) with `.venv/bin/python examples/pipecat/booking.py`. Use a fresh quickstart workspace. No judge or Ollama service is needed for this exercise.
2. Start Studio in another terminal.

   ```sh
   STUDIO_PIPECAT_URL=ws://127.0.0.1:19834/slow STUDIO_PIPECAT_RESULTS=1 .venv/bin/agent-studio serve ../booking-lab
   ```

3. Edit **Reschedule an appointment**. Choose **pipecat**. Add a **Tool result** check for tool `reschedule`, field `day`, expected value `Friday`, turn 2. Save and run.
4. Look for “Let me check.”, the tool call, a result about 1.2 seconds later and “Friday at ten.” on the same turn. The result check should pass. This example uses text. It cannot confirm what was audible.
5. Restart Studio with `STUDIO_PIPECAT_RESULTS=0` or unset it. Run again. The argument check should still pass and the result check should be **Inconclusive**. Previously recorded results remain available.

Studio preserves named, non-null results when the call ID and tool name match an in-progress call. A repeated completion cannot supply a second result. For a JSON object, use the top-level field name. For a string, number, boolean or array, use `value`. A cancelled call, absent result or bot that withholds results provides no evidence for that result check. Enabling capture does not replace tool handlers or undo their actions.

If an agent replies once and finishes a tool without speaking again, Studio waits at least 800 ms after the last completion for another reply. A turn with no agent reply can still time out.

If you interrupt while a tool runs, its result appears in arrival order but counts toward the turn that requested it. When a result event exceeds 128,000 characters in Studio's JSON representation, Studio keeps an empty result with a size warning and continues listening. A check that needs a missing field is **Inconclusive** unless another result already proves failure. Return fewer fields from the test bot to inspect the result.

### Use your microphone

Try the same phrase twice to check how the bot handles a different pronunciation. Use a test bot with isolated tools and fictional details. It can act on anything you send.

1. Open Studio on localhost or 127.0.0.1 in a browser with Web Audio and microphone support. Select **pipecat-audio** or **pipecat-speech** with the voice settings above. Both targets require caller synthesis for typed turns. Spoken turns skip synthesis.
2. Select a scenario with one attempt, choose **Interactive** and **Start session**. Check whether **Save call audio** is on. Microphone capture makes a temporary local clip. Sending the clip shares it with the target. When the session is waiting, choose **Record** and allow microphone access. Speak when the timer appears.
3. Use **Mute** to record silence while the timer continues. **Unmute** resumes input. Choose **Stop** or wait 30 seconds. **Preview** plays the clip locally. **Discard** clears it. Leaving the run clears an unsent clip. Hiding the tab during capture stops and discards the recording.
4. Check the target and recording status. **Send audio** sends the clip to the configured bot. Wait for the response or [interrupt a speaking agent](#interrupt-a-speaking-agent). Choose **End and evaluate** to grade the session.

The transcript shows **Voice input** and its duration. If the bot reports what it heard, compare **Caller as recognized by target** with what you said. A missing recognition event leaves the words unverified. Studio saves sent audio only when you enable [Save call audio](#review-call-audio) for a two-way session. The bot and its providers have their own retention settings.

If capture fails, check browser and system microphone permissions, select a working default input, then retry. During speech, choose **Record reply** again or wait for the text field to return when the agent finishes. If another client has already sent the turn, check the transcript before recording again. For repeatable input, [send a WAV file](/agent-studio/guides/automation/#send-a-wav-file). Each new clip starts with the microphone on.

### Watch partial recognition

Use **pipecat-audio** or **pipecat-speech** to check how the target interprets a caller’s words as it receives audio. Open **Transcript** during a scripted or interactive run. For microphone turns, recognition starts after you send the clip. Recording and preview stay local.

1. Send a phrase such as “Book Friday afternoon.”
2. Look for **Caller as recognized by target** with an **Interim** label. The same row can change from “Book five” to “Book Friday” as more speech arrives.
3. Check the numbered recognition event for the final wording. If the target never confirms the words, the interim row disappears when the turn ends. Studio never saves or grades the interim text.

For Pipecat, Studio ignores an exact repeat of the last final recognition message within a caller turn when the target provides a timestamp. A change to the timestamp, speaker or wording keeps both events. Without a timestamp, Studio keeps both because the caller may have repeated a word.

If you see only the final result, try a longer sentence. Short updates can fall between snapshots. Check that the bot’s speech recognizer emits interim results and forwards them in RTVI `user-input` messages with `input_type` set to `transcription` and `final` set to `false`. The target controls this feature. Changing Studio’s reply transcription profile affects the agent’s audio only.

You can also [watch recognition from another client](/agent-studio/guides/automation/#read-partial-recognition).

### Interrupt a speaking agent

Use this when you want to choose the moment to correct the bot. For repeatable timing, [schedule an interruption](#test-an-interruption) instead.

1. Start an [interactive microphone session](#use-your-microphone) and ask a question that takes a few seconds to answer. Try “List the available times for every day this week.”
2. Choose **Record reply** while the bot is thinking or speaking. Say “Just Friday, please.” The microphone records locally for up to 30 seconds. The browser shows speech status without playing the bot’s audio.
3. When **Agent speaking** appears, choose **Interrupt now** to stop capture and send the clip immediately. To listen first, choose **Stop**, then **Preview**. You can still interrupt while the bot is speaking.
4. Look for **Caller sent** and the delay in milliseconds. Only **Target reported an interruption** confirms the bot acknowledged it. Check the next reply separately to see whether the bot followed the correction. If the agent finishes before you interrupt, review the unsent clip and send it separately or discard it. When the session is waiting, choose **End and evaluate** to grade the evidence.

If the bot finishes first, Studio disables **Interrupt now**. Stop recording and choose **Send as next turn** or **Discard**. A late request never becomes a regular turn automatically. If delivery is uncertain, check the transcript before retrying. An interruption cannot undo a tool action.

If another client sends first, **Turn changed** appears. Your unsent clip stays in this tab while the session continues. You can preview it and decide whether to send it as the next regular turn when the bot finishes. Leaving the session clears the clip.

The target must report speech start after inference begins and speech stop or interruption when it finishes. If the indicator never appears, check the bot’s events or try a longer reply. For a short speaking window, [prepare a WAV in advance](/agent-studio/guides/automation/#interrupt-with-a-wav-file).

### Test an interruption

Can a caller correct a date while the bot is still talking? Choose a bot that speaks its replies and reports speaking events. Use an isolated test account. Both caller lines can trigger real tools.

1. Choose **Edit** and set **Default target** to **pipecat-audio** or **pipecat-speech**. Enter at least two caller turns. Try “Please read me the available times on Thursday” followed by “Sorry, I meant Friday.”
2. Enable **Interrupt the agent**. Choose **Turn 2** and a delay such as **250** ms. This sends the second line a quarter second after the target reports that it started speaking in response to the first.
3. Choose **Add check**, enter a name and select **Target reports interruption**. Set **Turn** to **2**. Add a separate **Agent says** check for “Friday” on turn 2 to verify the correction.
4. Save changes and launch a **Scripted** run. Select the interruption check to highlight the send and the target report in the transcript.

On raw WebSocket, Vapi voice, LiveKit and Retell voice calls, Studio listens for a distinct reply even if the previous speech continues into the correction. A gap of at least 200 ms separates the two. If they stay mixed, review the interruption event. Studio excludes ambiguous speech from grading. With no separate reply, the attempt can end with a missing response.

When you [remove a caller turn](/agent-studio/guides/write-a-test/#remove-a-caller-turn), review the affected checks and interruption. Reassign or remove any interruption that loses its line or moves to turn 1.

Studio prepares both lines with the selected caller voice before the first send. The measured delay runs from the target’s speech signal to local playback dispatch. Network and audio buffering can change when the bot hears the caller. The first turn’s latency includes preparation of both lines.

If the bot finishes first or supplies a reply without a speech signal, Studio sends the line as a regular turn and marks the window missed. Once Studio queues that regular turn for Pipecat, a new draft cannot cancel it or open another interruption window. Studio waits for any further speech to finish. Try a shorter delay or a longer first reply to test an overlap.

If the report is missing, check that the bot sends `bot-started-speaking` after `bot-llm-started` and reports `bot-interrupted` before starting the next inference. A normal speech stop alone leaves the check **Inconclusive**. If the first reply itself never arrives, inspect the execution error.

To check where speech stopped, use **pipecat-speech** and [save call audio](#review-call-audio) with permission. A recording can include part of a word that never appears in the transcript. Compare the audio with **Generated reply**, then check that the correction cites the next **Agent · transcribed audio** event. Rejudging uses the saved events and cannot recover a missing word.

Use [the YAML example](/agent-studio/reference/definitions/#scripted-interruptions) to run the same test from automation.

### Grade the audio response

Enable **pipecat-speech** by configuring both synthesis and recognition. On a Mac, [transcribe replies on device](/agent-studio/guides/speech-profiles/#transcribe-replies-on-a-mac) with `STUDIO_STT_URL=apple`. Studio checks permission and Dictation before connecting.

For Wyoming, set `STUDIO_STT_URL` to the recognition server, for example `wyoming://127.0.0.1:10300`. To [set up Faster Whisper](/agent-studio/guides/speech-profiles/#start-faster-whisper-with-studio), leave `STUDIO_STT_MODEL` unset and review the download in **Settings → Integrations**. Other servers can accept a model name in `STUDIO_STT_MODEL`. For [Wyoming Apple Speech](/agent-studio/guides/speech-profiles/#use-wyoming-apple-speech-on-a-mac), choose the language on the bridge.

For HTTP, set `STUDIO_STT_URL` to the base URL of your compatible transcription service and `STUDIO_STT_MODEL` to its model name. Optionally supply `STUDIO_STT_KEY`. Studio posts WAV segments to `/audio/transcriptions`. For [hosted recognition](/agent-studio/guides/speech-profiles/#transcribe-replies-with-a-hosted-service), choose Deepgram, ElevenLabs or OpenAI. Each receives audio and can incur charges.

The bot must support bidirectional audio and forward its synthesized output through the eval transport. Studio labels the LLM draft **Generated reply** and the separately recognized speech **Agent · transcribed audio**. Agent text checks use the latter. Recognition errors can change a verdict. Missing audio does not fall back to the generated draft.

A long pause can split one reply into several transcript events. Studio waits for the bot to stop speaking, for recognition to finish and for outstanding tools to return. With Pipecat 1.19.0 it also waits for buffered audio above Pipecat’s silence threshold. If a turn times out after the last words, check the bot’s stop signal and any continuing background audio.

For a spoken correction, keep the speaking signal active through the pause. Confirm that both phrases appear on the same turn and that a check for the correction cites the later event.

### Review call audio

Use this when you need to hear a pronunciation, a pause or a discrepancy between the draft and what the bot said. Recording is off by default. Only record test conversations you have permission to retain.

1. Select **pipecat-speech**, **websocket**, **deepgram**, **elevenlabs**, **livekit**, **openai-realtime**, [Vapi voice](/agent-studio/guides/vapi/) or [Retell voice](/agent-studio/guides/retell/) with [both speech profiles configured](/agent-studio/guides/speech-profiles/). For a suite, every target must support two-way audio.
2. Enable **Save call audio** and start the test. **Set up rerun** keeps the profile choices and resets recording to off.
3. After the attempt completes, choose an attempt if the test repeats. Use the player above **Transcript** to listen or seek. **Download WAV** saves a separate copy. The file mixes the caller’s sent audio and the audio the bot sent to Studio. It cannot confirm what reached a remote caller’s speaker.
4. For Pipecat, compare **Generated reply** with **Agent · transcribed audio**. The transcript still determines the result. Rejudging uses existing events and never sends the WAV to a judge.

If the player is missing, check the target and whether you enabled recording for this launch. Cancelled or failed attempts and workers that exit without saving audio have no playable file. Check that the bot returns audio and the workspace has free disk space. If Studio stops unexpectedly, restart it with the same workspace. Startup removes unfinished recordings and preserves earlier saved attempts.

In a plaintext workspace, if Studio says **Recording missing**, restore the original file to `.agent-studio/<run-id>-<attempt>.wav` using the full run ID and an attempt number starting at 1. Studio skips symbolic links. Playback returns on the next refresh without a new call.

By default, new workspaces keep saved calls in [encrypted history](/agent-studio/guides/encryption/). Playback decrypts audio on demand. New encrypted recordings are limited to 128 MiB per attempt. If a recording exceeds that limit, Studio reports the reason and keeps the transcript and evaluation. Plaintext workspaces, including those created with `init --plaintext`, retain separate WAV files until migration. Local clients with access to Studio can retrieve and delete recordings. Wait for playback or downloads to finish before deleting audio. After the run finishes, **Delete audio** removes only the selected attempt’s audio after confirmation. The transcript, tool data and grades remain. Remove downloaded copies and backups separately. See [automation commands](/agent-studio/guides/automation/#record-a-two-way-test) for CLI and MCP access.

### Seek to a reply in saved call audio

When a supported PCM run has an opt-in recording, expand **Recording chapters** or select **Seek to reply** beside a transcript event. For a check that cites a mapped reply, use **Seek to cited reply**. Studio moves the player to that reply and keeps keyboard focus on the selected action. Use the audio player to start or resume playback.

Studio calculates positions from the recorded packets and the recorder’s pause handling. Chapter markers are available for new PCM recordings made with the verified Pipecat 1.19.0 recording layout. Older recordings and other layouts can still be played from the normal controls. When audio is unavailable or deleted, the original evidence and transcript remain readable.

### Inspect observed voice timing

Open **Voice timing** above the transcript in a saved voice attempt. Supported PCM targets and Pipecat two-way speech record stages on the Studio audio worker’s monotonic clock. The view shows p50 and p95 using nearest rank, and the sample count for each stage. Choose **Slowest reply** to inspect its evidence event.

- **Prepare caller audio** measures local preparation, including speech synthesis for scripted text or resampling for a supplied clip. Interrupted and deferred clips may lack this measurement.
- **Caller end to first non-silent reply packet** starts after Studio sends the final caller clip frame and ends at the first non-silent reply packet it observes. This includes any network delay and provider processing. Studio leaves the value unavailable when audio overlaps.
- **First to last non-silent reply packet** measures arrival times. It may be zero for a single packet and can differ from the duration heard in playback.
- **Last non-silent reply packet to recognition start** includes Studio’s reply-boundary wait and recognition input preparation. **Recognize reply** measures the recognition call itself.

For **pipecat-speech**, Studio measures caller preparation once before handing the clip to Pipecat. With Pipecat 1.19.0, the worker checks each incoming packet for speech before sample rate conversion, playback and silence insertion. A silent packet stays out of the timing even if the conversion filter carries over sound from the preceding packet. It measures the gap from the caller’s final send only when it sees the output queue drain before the reply arrives. A single non-silent packet can play for seconds and still show a packet span of **0 ms**.

Packet times cover the first reply to an uninterrupted input when the nonzero samples after conversion match the speech clip sent for recognition. Studio compares these samples in memory. This check never turns on recording. A queued second reply, dropped audio, an interruption or another Pipecat version can leave the packet stages blank.

Recognition time requires one pending segment matching the complete spoken reply. Studio checks when Pipecat first heard the segment to exclude speech carried over from an interrupted turn. If several segments are pending together, recognition timing stays blank until the next caller input. If Pipecat supplies no segment start, timing stays unavailable. An interrupting input has no preparation sample.

The attempt’s `voice_timing` map in REST is keyed by saved reply event ID. It identifies `pcm-observed-v1` and `worker-monotonic`. Greetings and ambiguous audio do not supply samples. Earlier runs, Pipecat without reply recognition and other adapters without these checkpoints report unavailable. Open **Triage, reports and baseline**, choose **Compare launches**, then expand **Compare voice timing** to see the baseline and current percentiles. The comparison groups matching setups by saved target, adapter and mode, and counts absent or incompatible measurements as missing. The exported comparison includes the stage aggregates without adding transcripts. The existing **Latency** check still uses its send-to-reply metric.

## Hosted voice calls

For [direct Vapi audio](/agent-studio/guides/vapi/) or [Retell web calls](/agent-studio/guides/retell/), enable voice for a named account and configure both speech roles. Select the voice target explicitly. Every attempt can incur charges.

## Hosted chat adapters

These are experimental client integrations tested against HTTP fixtures. For saved accounts, [choose or refresh an agent in **Test setup**](/agent-studio/guides/accounts/#switch-or-refresh-targets). The table shows the original environment-only settings. Studio runs the test loop. Traffic and tool execution still reach the provider. Start with one scenario and one attempt.

| Target | Environment variables | Behavior |
| --- | --- | --- |
| vapi | STUDIO_VAPI_KEY, STUDIO_VAPI_ASSISTANT_ID | [Vapi chat](https://docs.vapi.ai/chat/quickstart) chained with previousChatId |
| vapi-squad | STUDIO_VAPI_KEY, STUDIO_VAPI_SQUAD_ID | Same API using a squad identifier, subject to provider support |
| retell | STUDIO_RETELL_KEY, STUDIO_RETELL_AGENT_ID | [Retell chat](https://docs.retellai.com/api-references/create-chat) with one chat per attempt and an end request on cleanup |

Use chat-capable agents. A phone-only configuration may reject a chat. Studio does not provision a phone number or make a phone call. If a request fails after submission, inspect provider logs before retrying. Repeated attempts create new sessions. Studio rejects duplicate JSON fields in hosted chat responses and tool arguments. Check the provider record before retrying an ambiguous response.

### Verify a Retell chat ended

Use a test chat agent with a known answer and no external tools. Run one fictional turn, inspect its cited reply and locate the chat in Retell by agent and start time. Use the chat ID to confirm it ended. In the live exercise a Friday answer passed at event 2. [Get Chat](https://docs.retellai.com/api-references/get-chat) returned `chat_status` of `ended`. Rejudging the saved reply opened no new chat. A passing answer alone does not confirm cleanup.

A chat agent can end the conversation itself. In a live test, the agent confirmed Friday and invoked its built-in end function. Retell rejected Studio’s [End Chat](https://docs.retellai.com/api-references/end-chat) request with HTTP 400. Studio checked Get Chat once and verified the same chat ID, agent ID and an `ended` status. The reply and tool checks passed, and the run completed. Studio discards the transcript from this lookup.

**If Studio cannot confirm that the chat ended**, check the Retell dashboard at the time of the indicated attempt before retrying. Cancelling during creation can leave Studio without a chat ID. Studio accepts HTTP 200 or 204 from End Chat. Only a 400 triggers the extra lookup. It must return HTTP 200 and a matching record with unique fields within the 4 MiB limit. A [202 response](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.3) means processing is pending. An unconfirmed end stops further attempts. A passing answer grade can remain alongside an execution error. The [launch gate](/agent-studio/guides/verification/) counts that run as incomplete.

### Check a Retell chat tool call

Use a designated chat agent with a harmless test tool. Run one fictional conversation and open the saved transcript. When a [chat completion](https://docs.retellai.com/api-references/create-chat-completion) includes a `tool_call_invocation`, Studio records the tool name and JSON arguments at that point in the turn. The arguments become part of the transcript and can reach a judge. Keep them free of secrets.

For an argument check, try tool `reschedule`, field `day` and expected value `Friday`. Open the check to inspect its cited event. Tool and field names in checks must start with an ASCII letter or digit and can include underscores, dots and hyphens. Each name can have up to 80 characters. You can still read other names in the transcript.

Retell can send an empty string instead of a JSON object for a built-in tool. Studio saves the invocation with no argument fields and keeps the next agent reply. To try this with fictional data, give a test agent only the [Extract Dynamic Variable](https://docs.retellai.com/build/single-multi-prompt/extract-dv) tool named `capture_day`. Ask the agent to extract the requested weekday and repeat it. Use Friday and Thursday as the allowed values.

In a live chat, **Tool called** passed at event 2 and the Friday answer passed at event 3. A check for the `day` argument remained **Inconclusive** at event 2. The provider returned the day in its tool result. Studio never copies a result into a missing argument.

Studio skips raw tool replies, call identifiers and provider reasoning metadata from these messages. An observed invocation does not prove that the tool succeeded. Missing tool evidence leaves checks for unobserved calls inconclusive. Malformed nonempty arguments can stop the run. Studio still requests [End Chat](https://docs.retellai.com/api-references/end-chat) after an error if it has the chat ID.

### Use separate hosted accounts

Give each test account a short name such as `qa`. Anyone who can run a scenario on this server can use **every configured target**. For separate access permissions, start separate instances with only the credentials each one needs. Choose names safe to show in YAML and run history. Use a new name if you change which account a target represents.

For example, inject `STUDIO_VAPI_QA_KEY` and `STUDIO_RETELL_QA_KEY` into the server environment with your secret manager. Replace the example IDs below with IDs from those test accounts. Omit either provider if you only need one.

```sh
export STUDIO_VAPI_PROFILES=qa
export STUDIO_VAPI_QA_ORG_ID=example-org
export STUDIO_VAPI_QA_ASSISTANT_ID=example-assistant
export STUDIO_VAPI_QA_SQUAD_ID=example-squad
export STUDIO_RETELL_PROFILES=qa
export STUDIO_RETELL_QA_AGENT_ID=example-chat-agent
.venv/bin/agent-studio serve ../booking-lab
```

1. Open **Confirm an existing booking**. Check that **Target** offers `vapi.qa`, `vapi-squad.qa` and `retell.qa` for the IDs you set. These environment aliases come from server configuration.
2. Choose one target and run once. From the CLI use `.venv/bin/agent-studio run confirm --target vapi.qa --wait`. The same name works in YAML and in the `target` field of REST and MCP runs.
3. Check the target name on the run. The example check passes when the agent replies with “Thursday at 10”. Check the transcript before retrying a failed assertion.

Before sending a conversation on **each attempt**, Studio reads the [Vapi assistant](https://docs.vapi.ai/api-reference/assistants/get) or [squad](https://docs.vapi.ai/api-reference/squads/get) and requires both the configured ID and organization to match. For [Retell chat agents](https://docs.retellai.com/api-references/get-chat-agent), Studio checks that the profile key can read the exact agent ID. This does not independently establish Retell organization membership.

If verification fails, execution ends with an error before Studio starts a chat. Check read access, the test account, its IDs and connectivity, then restart after correcting settings. A successful lookup cannot prevent changes to the deployed agent or its tools.

For a second account, use a comma-separated list such as `STUDIO_VAPI_PROFILES=qa,lab` and set the corresponding `STUDIO_VAPI_LAB_*` variables. Each name must be unique per provider, start with a lowercase letter and use up to 32 lowercase letters, digits or underscores. The name `default` is reserved. Each profile needs its own key and at least one ID. Vapi also requires the organization ID. Missing settings prevent startup. Studio never borrows default credentials for a named profile.

The original unqualified targets keep their existing behavior. Set `STUDIO_VAPI_ORG_ID` to enable the same checks on `vapi` and `vapi-squad`. For Retell, use a named profile to enable the lookup.

## Reproduce a Pipecat regression locally

This repository includes a small Pipecat bot that emits deterministic LLM and function-call frames. It uses the FastAPI eval transport. The test bot has no scheduling backend and accepts text input only. Run it from a separate terminal at the repository root after the voice extra is installed.

```sh
.venv/bin/python examples/pipecat/booking.py
```

Set `STUDIO_PIPECAT_URL=ws://127.0.0.1:19834/eval` when starting Studio. In **Reschedule an appointment** choose **pipecat**, run the test, check the Thursday argument, then open **Triage, reports and baseline** and choose **Pin this run**. Stop Studio. Start it again with the same directory and the URL ending in `/fixed`. Run the scenario again against **pipecat**. Expect a passing grade and a comparison showing the changed argument outcome.

Each Studio Pipecat session uses a separate Python process. This isolates the transport's signal handling from the server. Stop the bot and server with Ctrl+C in their respective terminals when done.
