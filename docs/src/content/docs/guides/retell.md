---
title: Test Retell web calls
description: Enable a voice agent on a saved Retell account, run a short audio test and verify its status and cost.
sidebar:
  order: 6
---

Use an active Retell voice agent backed by a **conversation flow** or **Retell LLM**. Studio uses [Retell web calls](https://docs.retellai.com/api-references/create-web-call) over WebRTC. It does not need a phone number. For chat, [save the account](/agent-studio/guides/accounts/) and choose a chat agent instead.

:::caution[Review the agent before you call]
Each attempt can incur charges, invoke tools or trigger webhooks. Use an isolated test agent. Check its latest version, including draft edits, call duration limit, data storage and recording settings in Retell. Turning off Studio recording only controls the local audio copy. Anyone with access to this Studio server can use enabled targets.
:::

**Verification status.** A deployed, user-first conversation flow answered a short fictional audio question using the v3 gateway with aiortc 1.18.0 and PyAV 19.1.0. Separate checks with Wyoming Faster Whisper 3.13.0 and Apple recognition captured the acknowledgment. Both calls ended and returned costs. The live exercise used per-call limits and basic data storage. Normal Studio runs use the selected agent’s settings. A separate Retell LLM web call verified an agent-first greeting, a spoken correction and an encrypted local recording.

## Check audio without a call

From a checkout with the `voice` and `retell` extras and development dependencies installed, run

```sh
.venv/bin/python -m pytest -q tests/test_retell.py::test_gateway_sends_pcm_and_only_a_session_token
```

Expect **1 passed**. Two local WebRTC peers exchange a tone over loopback. The test checks for audio in both directions and closes the simulated session. It needs no key, microphone or provider access. A skip means the audio check did not run. A pass still leaves the hosted relay, agent and speech services to verify.

## Enable voice calls

1. Start Studio with the `voice` and `retell` extras. From a source checkout, run `uv run --locked --extra voice --extra retell ags serve`. Keep any other extras and workspace path you already use.
2. In **Settings → Integrations → Provider accounts**, choose **Add account** and select **Retell**. For a [saved account](/agent-studio/guides/accounts/#replace-or-remove), select **Manage** and leave the key blank. Select **Enable voice calls** and **Verify and save**. This reads the agent catalog without starting a call. A voice-only account can show **No chat targets**.
3. Configure [Caller voice and Reply transcription](/agent-studio/guides/speech-profiles/). Check Settings for missing roles, keys or installation steps. Use **Refresh targets** in **Test setup** after changing agents in Retell.
4. Select a scenario with one attempt and one short fictional turn. In **Test setup → Target**, choose the agent under the correct account and check the **Voice** label. A chat agent can have the same name.
5. Start the test. Studio checks the selected agent and its response engine to learn who speaks first. It requests that agent version and verifies the web call before sending audio. A greeting appears separately. Check the transcribed reply and cited evidence. A local send alone cannot prove that the agent heard an interruption or executed a tool.

If a test cuts off the first reply, check the next answer and the interruption separately. **Inconclusive** on the interruption can appear alongside a passing answer. If an older installation loses the answer after overlapping speech, check for the [interrupted reply fix](https://github.com/TheFancyRobot/agent-studio/pull/101) before starting another paid test. An [upgrade](/agent-studio/guides/upgrade/) preserves the original result. It cannot recover audio that was never recorded.

For automation, [import the named account](/agent-studio/guides/accounts/#automate-setup) with `save_account retell qa --voice`. Read the complete `retell-voice.qa.…` key from `project.targets`. The server environment alias `retell.qa` continues to select chat. You can also [send a WAV file](/agent-studio/guides/automation/#send-a-wav-file) during an interactive run.

## Verify a spoken correction

Use a test agent that greets the caller, lists several times for Thursday and answers “Friday is available at noon” for Friday. Keep real booking and transfer tools disconnected. Check costs and obtain recording permission first.

1. Set the first turn to “Please list every available time on Thursday.” Set the second to “Sorry, I meant Friday. What about Friday?”
2. [Interrupt the reply](/agent-studio/guides/connect/#test-an-interruption) on turn 2 after 260 ms. Require **Agent says** to contain `Friday` on that turn. Add **Target reports interruption** as an optional check.
3. Run one attempt. Look for the greeting outside the graded turns. Open the cited Friday reply and inspect the preceding interruption event. If you enabled local recording, use the reply marker to check the audio.
4. [Refresh call details](#refresh-call-details) to confirm termination. Rejudge the saved run to check the same evidence without a second call.

In the live exercise, the Friday reply passed at event 4. The optional check stayed inconclusive at event 3. If the first reply ends too soon, a missed interruption can still produce a correct answer. If speech overlaps without a clear break, inspect the recording before drawing a conclusion.

## Check the agent version

Find **Provider version** next to the call ID. Studio saves the version it read from Retell when it verified that specific web call, even if the audio exchange later fails. If you supplied a [deployment label](/agent-studio/guides/changes/#record-the-agent-version) such as `retell-v2`, check whether it matches. Investigate a difference before relying on a passing grade. Refreshing call details leaves this record unchanged. Earlier runs and calls that failed setup may have no version. Cancelling during verification can leave a receipt without a verified version. Refreshing that receipt never adds a deployment observation.

In a live check, three versions of a test agent answered the same Thursday question. Version 0 answered Thursday, version 1 answered Friday and version 2 returned to Thursday. The [comparison](/agent-studio/guides/regressions/) showed a regression and then a recovery based on the replies. A stale `retell-v0` label on the middle call showed a mismatch without changing the grade.

## Refresh call details

If setup times out or you cancel while Studio checks a new ticket, the attempt keeps the returned call ID when it passes format checks. That ID alone does not confirm a connection. Before sending a stop request, Studio reads the call again and checks that the ID, web call type and selected agent match and the status is `registered` or `ongoing`.

On cancellation Studio finishes its hangup check before releasing the job. If the gateway and fallback stop request cannot confirm hangup, the affected attempt shows a warning even after a cancellation or an earlier error. Studio opens that attempt by default. From another attempt, choose **Check hangup** to find the right call ID and refresh its status.

On a finished attempt, select **Refresh call details** or run `.venv/bin/agent-studio refresh_call RUN_ID --attempt 1`. Studio reads the [saved call](https://docs.retellai.com/api-references/get-call) using the original target. It stores status, check time and any available end reason and USD cost. Refreshing leaves the grade unchanged and never creates another call.

- **No voice target** — verify that voice is enabled on the saved profile, the agent is active, both speech roles are ready and both extras are installed. An environment profile with the same name takes precedence.
- **Setup failed** — check agent and response engine read access, web call creation and call read and stop access. Custom LLM engines are unsupported. The network must allow HTTPS to the Retell API and TLS on port 443 to the Retell TURN relay. Studio requires the gateway transport with a secure Retell relay.
- **Connection failed or hangup uncertain** — check the receipt and Retell dashboard before retrying. An unused ticket can stay `registered`. An `ongoing` call is connected. End any remaining active call in Retell. If you have no saved call ID, check the provider logs by time.
