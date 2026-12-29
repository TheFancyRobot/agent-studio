---
title: Compare speech profiles
description: Try different caller voices and reply transcription models on the same Pipecat agent.
sidebar:
  order: 5
---

A **caller voice** turns your script into audio (TTS). **Reply transcription** turns the bot’s audio back into text (STT) for evaluation. These choices affect Studio’s side of the conversation. Your bot keeps its own models and tool handlers.

## Set up two voices

Use a [Pipecat agent with audio input](/agent-studio/guides/connect/#pipecat) and install the voice extra. The bundled text-only booking bot cannot take audio. The following macOS example assumes your test bot listens on port 8766. Check `say -v '?'` and replace Albert with an installed voice if necessary.

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:8766
export STUDIO_TTS_URL=apple
export STUDIO_TTS_PROFILES=alternate
export STUDIO_TTS_ALTERNATE_URL=apple
export STUDIO_TTS_ALTERNATE_VOICE=Albert
.venv/bin/agent-studio serve ../booking-lab
```

1. Choose a scenario the bot can answer and select **pipecat-audio**. Check the target’s tools before launching. Use a test account with isolated handlers.
2. Choose **default** under **Caller voice**. Run the test, inspect the reply, then open **Triage, reports and baseline** and choose **Pin this run**.
3. Select **Set up rerun**, change **Caller voice** to **alternate** and run. Check the voice listed with the transcript. Comparing with the pin should show **Speech profiles differ**.
4. Inspect the results for each turn. This mode evaluates generated reply text. To evaluate what the bot said aloud, use **pipecat-speech** with a transcription profile.

## Transcribe replies on a Mac

Use Apple’s on-device recognition to check what the bot says aloud, even if it differs from the generated reply. This works independently of the [caller words reported by the target](/agent-studio/guides/connect/#watch-partial-recognition). You can pair it with any caller voice.

In a signed-in macOS desktop session, install the voice extra and check `xcrun swiftc --version`. If the compiler is missing, install the Xcode Command Line Tools with `xcode-select --install`. Check **System Settings → Keyboard → Dictation** and [enable Dictation](https://support.apple.com/guide/mac-help/mh40584/mac) for the language the bot speaks. The Mac must support recognition on device for that locale.

Start with a [two-way Pipecat agent](/agent-studio/guides/connect/#grade-the-audio-response) and a test workspace. Replace the WebSocket address and workspace path. In a fresh shell, run

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:8766
export STUDIO_TTS_URL=apple
export STUDIO_STT_PROFILES=mac
export STUDIO_STT_MAC_URL=apple
export STUDIO_STT_MAC_MODEL=en-US
.venv/bin/agent-studio serve ../booking-lab
```

1. Select **pipecat-speech** and choose **mac** under **Reply transcription**. From the CLI, run `.venv/bin/agent-studio run confirm --target pipecat-speech --stt mac --wait`. Use `"stt": "mac"` with REST or MCP.
2. On first use, allow **Agent Studio Speech** to use Speech Recognition on the Mac running Studio. macOS normally remembers your choice across tests and restarts. The helper uses the bot’s audio and needs no microphone access. Studio tests a short silence before each connection. A failed check stops the attempt before the bot can act.
3. Compare **Generated reply** with **Agent · transcribed audio**. If the bot drafts “Thursday” and says “Friday,” a check for “Thursday” fails. The final transcript and selected locale stay with the run. Saving call audio is a [separate choice](/agent-studio/guides/connect/#review-call-audio).

For an unnamed default, set `STUDIO_STT_URL=apple`. The optional `STUDIO_STT_MODEL` field selects an exact locale such as `en-US` (default) or `fr-CA`. Omit API keys. Restart the server after changing settings.

### Helper cache and troubleshooting

If native Apple recognition is unavailable, choose another configured profile under **Reply transcription** to run without the Apple helper. Studio checks the selected profile and never switches it automatically.

Studio builds the helper once in `~/Library/Caches/com.thefancyrobot.agent-studio.speech/` for your macOS account. Workspaces reuse the same app. At startup, Studio verifies the app’s local signature and rebuilds a missing or damaged helper. Changes to the helper code, app metadata or CPU architecture also trigger a new build. A new build may prompt for permission again.

To force a rebuild, stop all Studio services on this Mac, move the helper cache folder above to the Trash and restart Studio. The cache contains only app files. Clearing it leaves your workspaces, recordings and test results intact.

- **Cannot start the Apple speech helper.** Studio waits up to 10 seconds for the helper to connect. Start Studio from a logged-in desktop session on the Mac and check whether macOS blocked the app from opening.
- **No prompt or access denied.** Check **System Settings → Privacy & Security → Speech Recognition** on the server Mac. Once the helper connects, you have up to 45 seconds to allow access and complete the silent check. Retry if the check times out.
- **Recognition unavailable.** Check the locale spelling, Dictation and installed language assets. Try a shorter reply. Each segment including silence must fit in 60 seconds. Studio allows 45 seconds to transcribe each segment after the helper connects. A recognition error during the call stops execution. Check the transcript for tool actions before retrying.
- **Privacy.** Audio passes to the helper in memory. The helper checks [on-device support](https://developer.apple.com/documentation/speech/sfspeechrecognizer/supportsondevicerecognition) and [requires local recognition](https://developer.apple.com/documentation/speech/sfspeechrecognitionrequest/requiresondevicerecognition). Studio never falls back to another recognizer. Your target, voice provider and judge still follow their own data policies.

## Use local HTTP services

Set a default for each speech role in [Settings](/agent-studio/guides/settings/#connect-speech-and-an-agent), or use the variables below to define additional named profiles. Replace the example addresses, models and voice with values accepted by your services. Use an HTTP or HTTPS base URL the Studio machine can reach. Start Studio from the same shell after setting the variables. On any supported platform, these settings can replace the Apple example entirely.

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:8766
export STUDIO_TTS_PROFILES=local
export STUDIO_TTS_LOCAL_URL=http://127.0.0.1:8090/v1
export STUDIO_TTS_LOCAL_MODEL=kokoro
export STUDIO_TTS_LOCAL_VOICE=af_heart
export STUDIO_STT_PROFILES=fast,accurate
export STUDIO_STT_FAST_URL=http://127.0.0.1:8091/v1
export STUDIO_STT_FAST_MODEL=whisper-small
export STUDIO_STT_ACCURATE_URL=http://127.0.0.1:8091/v1
export STUDIO_STT_ACCURATE_MODEL=whisper-large-v3
.venv/bin/agent-studio serve ../booking-lab
```

Synthesis requires a compatible `/audio/speech` endpoint returning WAV. Transcription requires `/audio/transcriptions` and a bot that returns audio. Use the corresponding `_KEY` variable, such as `STUDIO_STT_FAST_KEY`, if authentication is required. Inject secrets through the server environment. Never put keys in profile names, URLs, model names, voice labels or scenarios.

:::caution[Where speech goes]
The synthesis service receives caller text. The transcription service receives recorded bot speech. HTTP sends this data and any API key without transport encryption. Check whether your service forwards requests elsewhere. There is no automatic fallback if a service fails.
:::

## Transcribe replies with a hosted service

Choose a recognizer independently of the target, caller voice or judge. A hosted recognizer receives the bot’s audio even when **Save call audio** is off. It may retain audio and transcripts and charge for each request. Use fictional data. Switching recognition services can change the verdict.

| Profile URL | Example model | Service |
| --- | --- | --- |
| `deepgram` | `nova-3` | [Deepgram prerecorded audio](https://developers.deepgram.com/docs/pre-recorded-audio) |
| `elevenlabs` | `scribe_v2` | [ElevenLabs Scribe](https://elevenlabs.io/docs/api-reference/speech-to-text/convert) |
| `openai` | `gpt-transcribe` | [OpenAI file transcription](https://developers.openai.com/api/docs/guides/speech-to-text) |

Keep your local default (`STUDIO_STT_URL`) or first named profile. With an existing two-way audio target and an encrypted workspace, append a named option on the server.

```sh
export STUDIO_STT_PROFILES="${STUDIO_STT_PROFILES:+$STUDIO_STT_PROFILES,}scribe"
export STUDIO_STT_SCRIBE_URL=elevenlabs
export STUDIO_STT_SCRIBE_MODEL=scribe_v2
export STUDIO_STT_SCRIBE_KEY_SOURCE=workspace
```

1. Restart Studio and [save a speech key](/agent-studio/guides/inference-keys/#save-a-speech-key) for `stt.scribe`. The ElevenLabs agent connection and caller voice use separate credentials.
2. Choose **pipecat-speech** and select **scribe** under **Reply transcription**. In the CLI pass `--stt scribe`. In REST or MCP set `stt` to `scribe`. Without a local default or earlier profile, **scribe** becomes the default.
3. Run one short test. Compare **Agent · transcribed audio** with the actual words. Studio asks Scribe to omit audio event tags. For Scribe and OpenAI, it reads the original `text` field and rejects encoded responses or JSON over 1 MiB. A missing transcript cannot be replaced by a draft.

The Scribe and OpenAI presets were checked against simulated HTTP responses. Confirm model access, key scope, supported segment duration and account limits before using a live service.

## Use a hosted caller voice

Deepgram and ElevenLabs can read the caller’s lines for any target that takes synthesized input. You can keep recognition local. This choice is separate from the target’s own speech services, including [Deepgram Voice Agent](/agent-studio/guides/deepgram/).

:::caution[Charges and data sharing]
The selected service receives caller text, including simulated turns and prepared interruptions that may never play. Each synthesis request can incur charges. Use fictional data and a limited test key. Keep an existing local voice as the default if you want hosted synthesis only on explicit selection.
:::

To keep keys in the encrypted workspace instead of the server environment, [save a speech key](/agent-studio/guides/inference-keys/#save-a-speech-key).

With the voice extra and an audio target configured, add either or both profiles to your server environment. This example assumes your secret manager supplies both API keys and an ElevenLabs voice ID you can use. To enable just one, list only that name and omit the other provider’s settings. Preserve any existing profile names in the list.

```sh
export STUDIO_TTS_PROFILES=aura,reader
export STUDIO_TTS_AURA_URL=deepgram
export STUDIO_TTS_AURA_MODEL=aura-2-thalia-en
export STUDIO_TTS_AURA_KEY="${DEEPGRAM_API_KEY:?Set a test key}"
export STUDIO_TTS_READER_URL=elevenlabs
export STUDIO_TTS_READER_MODEL=eleven_multilingual_v2
export STUDIO_TTS_READER_VOICE="${ELEVENLABS_VOICE_ID:?Choose a voice ID}"
export STUDIO_TTS_READER_KEY="${ELEVENLABS_API_KEY:?Set a test key}"
```

Restart Studio. Check **Caller voice** or run `.venv/bin/agent-studio project` to confirm the names without sending text. Without a default voice or an earlier profile, **aura** becomes the default. Select **reader** in the launcher or pass `--tts reader` to use ElevenLabs. Check the recorded speech profile after a short test.

[Deepgram](https://developers.deepgram.com/reference/text-to-speech/speak-request) selects the voice through the model alone. Leave its `_VOICE` unset. [ElevenLabs](https://elevenlabs.io/docs/api-reference/text-to-speech/convert) requires the voice ID, separate from the model. If synthesis fails, check the ID, model access, key permissions and quota before retrying. Studio requests uncompressed 16 kHz mono PCM, rejects unexpected content encodings and stops reading once the response exceeds 60 seconds of audio per line. Split long lines. No other provider is tried on failure.

## Use local Wyoming services

Use [Wyoming](https://github.com/OHF-Voice/wyoming) for either or both speech roles. The base Studio install includes the Wyoming client. For Pipecat audio tests, also install the voice extra with `uv sync --locked --extra voice`. Studio reuses running speech services. For reply transcription, you can [start Faster Whisper with Studio](#start-faster-whisper-with-studio). Start caller synthesis and other bridges, including [Wyoming Apple Speech](#use-wyoming-apple-speech-on-a-mac), separately.

In a fresh shell, replace the ports below with your own. If one service handles both roles, use its port for both. The bot still needs a Pipecat eval endpoint with two-way audio.

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:8766
export STUDIO_TTS_PROFILES=local
export STUDIO_TTS_LOCAL_URL=wyoming://127.0.0.1:10200
export STUDIO_STT_PROFILES=local
export STUDIO_STT_LOCAL_URL=wyoming://127.0.0.1:10300
.venv/bin/agent-studio serve ../booking-lab
```

Choose **pipecat-speech** and **local** for both roles. From another terminal you can run `.venv/bin/agent-studio run confirm --target pipecat-speech --tts local --stt local --wait`. Check **Agent · transcribed audio** for the final transcript. Partial text never counts toward the grade.

- Leave both services on their defaults or set `STUDIO_TTS_LOCAL_VOICE` and `STUDIO_STT_LOCAL_MODEL` to names your servers accept. Studio records the requested names. A blank value means the server decides. Give a changed deployment a new profile name to distinguish it in comparisons.
- Wyoming uses unencrypted TCP. Use only a trusted service on `127.0.0.1`, `localhost` or `[::1]` with an explicit port. Omit keys, paths, credentials, query strings and the TTS model field. Check whether the service itself sends data elsewhere.
- If a run fails, verify which port serves each role. Synthesis must stream 16-bit mono PCM at 8–96 kHz from audio-start through audio-stop. Recognition must return a nonblank final transcript of at most 64,000 characters. Each exchange has a 45-second timeout and a 16 MiB response limit.
- If a speech server stalls, cancel the run. Studio drops the connection and discards pending audio. The service may still process data it already received.

### Start Faster Whisper with Studio

Studio can install and run an English recognizer on your CPU. You need [uv](https://docs.astral.sh/uv/) on the Studio server’s `PATH`, a free loopback port and internet access for the initial downloads. Reserve the port for transcription. Studio skips its own port and ports assigned to caller synthesis.

1. Open **Settings → Integrations** and select **Configure** or **Manage** beside **Reply transcription**.
2. Choose **Wyoming**, enter `wyoming://127.0.0.1:10300` in **Wyoming address**, leave **Model name** blank and select **Save integration**. Saving stores the address without installing anything. Studio reuses a service that advertises an installed Wyoming recognizer. If another service occupies the port, choose a different one.
3. If the port is free, review **Use Faster Whisper on port 10300?** Select **Install and start** to approve installing [Wyoming Faster Whisper](https://pypi.org/project/wyoming-faster-whisper/3.13.0/) and its dependencies from PyPI and downloading [Systran’s base model](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66) from Hugging Face. Allow about 148 MB for the model plus space for the Python packages. Studio verifies the downloaded packages and model files against pinned hashes. If everything is installed, **Start Faster Whisper** starts it offline.
4. Watch for progress and a message that Wyoming transcription is ready. The warning for that port should clear. To check accuracy, run a voice test with a known reply and inspect **Agent · transcribed audio**.

Choose **Not now** to keep the address without downloading anything. If the helper is already installed, this defers startup until you restart Studio. Expand the question again to approve later. If you set `STUDIO_STT_URL` or a named Wyoming transcription profile in the server environment, open **Settings → Integrations** to review the same prompt. Starting Studio or opening Settings never downloads Faster Whisper or the model.

**On later starts**, Studio checks the configured ports after unlock. It reuses an existing service or starts the installed recognizer offline, including helpers prepared with the earlier manual instructions. On normal shutdown, Studio stops only the helpers it started and removes their [temporary WAV files](/agent-studio/guides/encryption/). These files can exist even with **Save call audio** off.

**If setup fails**, check `uv --version`, disk space, network access to PyPI and Hugging Face, and your port. Reopen Settings and approve again to resume with the components already installed. Setup needs compatible binary packages for your platform and Python version. If unavailable, use a separately managed Wyoming service.

Studio keeps the helper outside the workspace in `~/.local/share/agent-studio/wyoming/10300`, or under an absolute `$XDG_DATA_HOME` in place of `~/.local/share`. Your account must own the directories from the data home through the helper. Only you may write to them. Keep the port directory private (mode `700`).

### Restart Faster Whisper

If Faster Whisper stops during a test, you can restart the recognizer while Studio stays open. Check the saved attempt first. The agent may already have heard the caller. Restarting transcription cannot recover the missing reply.

1. Check that the recognizer’s port is free. In a container, check the memory limits and recent out-of-memory events. If the runtime and model are on a memory-backed volume, use private disk storage for them or allow more memory.
2. Open **Settings → Integrations**. Under **Reply transcription**, choose **Start Faster Whisper** for the saved port. A complete installation can start offline. If you see **Install and start**, verify the port and data directory before approving any downloads.
3. Check for the ready message. Verify speech with a known local reply before making another paid call. Review the original provider receipt and any tool activity separately.

### Use Wyoming Apple Speech on a Mac

If you already run [Wyoming Apple Speech](https://github.com/FI-153/wyoming-apple-speech/releases/tag/v2.0.5), use it for reply recognition and keep the built-in Mac voice for caller speech. For a Mac without a bridge, [native recognition](#transcribe-replies-on-a-mac) is simpler.

1. Configure the bridge for the bot’s language. For the English example, use `--uri tcp://127.0.0.1:10300 --language en-US --no-tts` when starting the bridge. These flags keep the service on this Mac and disable the bridge’s Siri voice engine. The bridge may request Speech Recognition permission and download language assets on first use.
2. In a fresh shell, set the Pipecat address and workspace path for your test. Leave `STUDIO_STT_BRIDGE_MODEL` unset. This bridge uses its configured language and ignores the Wyoming model name.

```sh
export STUDIO_PIPECAT_URL=ws://127.0.0.1:8766
export STUDIO_TTS_URL=apple
export STUDIO_STT_PROFILES=bridge
export STUDIO_STT_BRIDGE_URL=wyoming://127.0.0.1:10300
.venv/bin/agent-studio serve ../booking-lab
```

3. Choose **pipecat-speech** and **bridge** under **Reply transcription**, or run `.venv/bin/agent-studio run confirm --target pipecat-speech --stt bridge --wait`. Use `"stt": "bridge"` with REST or MCP. Check **Agent · transcribed audio** against what the bot actually said.

If you see a generated reply followed by an execution error, check the bridge logs. A worker that exits before recognition can return an empty transcript. Verify the language and the bridge’s own Speech Recognition permission. If macOS reports a missing usage description, run the bridge from a host that declares speech recognition usage or switch to the native profile. Studio never grades interim words as a final reply.

#### Use a Siri caller voice

**Try synthesis without granting Full Disk Access.** On macOS 26.5, the Wyoming Apple Speech v2.0.5 worker produced identical audio with `aaron-en-US-premium` in a terminal and in a one-time per-user `launchd` job. Full Disk Access was off in both tests. A persistent Homebrew service, another voice or a different macOS version may behave differently.

You can check the two roles separately. If synthesis works but the bridge cannot transcribe, keep the Siri profile for **Caller voice** and choose [native Mac recognition](#transcribe-replies-on-a-mac) or a separate [Faster Whisper](#start-faster-whisper-with-studio) port for **Reply transcription**. Verify the spoken reply and both recorded profile names. A ready message from the bridge alone does not establish that its recognition worker started.

To test with a Siri voice on the same bridge, restart the bridge without `--no-tts`. Look for **TTS enabled** and a voice ID in the bridge log. Replace `aaron-en-US-premium` below with an English voice ID the bridge can load.

Stop Studio and run these commands in the same shell as the bridge recognition example. Keep the Pipecat and recognition settings.

```sh
export STUDIO_TTS_PROFILES=siri
export STUDIO_TTS_SIRI_URL=wyoming://127.0.0.1:10300
export STUDIO_TTS_SIRI_VOICE=aaron-en-US-premium
.venv/bin/agent-studio serve ../booking-lab
```

Select **siri** under **Caller voice** and **bridge** under **Reply transcription**. The original Mac voice remains available as **default**. From another terminal, run `.venv/bin/agent-studio run confirm --target pipecat-speech --tts siri --stt bridge --wait`. For REST or MCP, specify `"tts": "siri", "stt": "bridge"`.

Studio records the requested voice. The bridge can substitute its default for an unknown name. For a voice-specific check, use a synthetic phrase and confirm the voice ID in the bridge’s debug log. Turn off debug logging after the check.

If the bridge reports no loadable voices, check the following before changing permissions.

- **No voices discovered.** Confirm the selected Siri voice has finished downloading in System Settings.
- **A voice failed to load.** Check the worker’s error and try another installed voice. The bridge maintainers have found [engine failures that looked like permission problems](https://github.com/FI-153/wyoming-apple-speech/pull/19).
- **Works interactively but fails as a service.** Check which user and Python interpreter run the service. Try the same phrase and voice in both contexts and compare the worker logs. If the logs show a file access denial, review the [bridge’s permission guidance](https://github.com/FI-153/wyoming-apple-speech/tree/v2.0.5#enable-siri-voices-tts) and [what Full Disk Access allows](https://support.apple.com/en-us/149699) before changing anything. Agent Studio can connect to the bridge without that permission. You can also keep the built-in Mac caller voice and use the bridge only for recognition.

## Choose profiles from automation

With the HTTP example above, open another terminal to list the profiles and launch a two-way speech test.

```sh
.venv/bin/agent-studio project
.venv/bin/agent-studio run confirm --target pipecat-speech --tts local --stt accurate --wait
```

The MCP `run` tool and `POST /api/runs` take the same names. For example, send `{"selection":"confirm","target":"pipecat-speech","tts":"local","stt":"accurate"}`. Inspect `targets.<target>.speech` in the project response for the available choices. The first entry for each role is the default. The run’s `speech` field records the selected names, providers, models and voices. A comparison’s `same_speech` checks those labels, not the private endpoint path or underlying model weights. Use distinct names when changing deployments.

## Defaults and recovery

- Existing `STUDIO_TTS_URL` and `STUDIO_STT_URL` configurations keep the name **default** for their respective roles. Otherwise the first name in each comma-separated list is used. Names start with a lowercase letter and contain up to 32 lowercase letters, digits or underscores. Use uppercase in environment variable names. The name `default` is reserved.
- Restart Studio when adding or removing profiles. You can switch between configured profiles on each launch without restarting. **Set up rerun** restores the recorded names. If one is unavailable, choose a replacement. **Rejudge** uses recorded evidence and sends no new speech.
- A suite override must work for every target in the suite. Mixed suites show shared controls and list individual defaults for the other roles. An invalid selection rejects the whole launch before any calls start.
- If the target is missing, check that the bot URL and synthesis are configured. Two-way audio also needs recognition. If the run fails, check the service URLs, installed voices, model IDs and keys. The list shows configured profiles and does not probe provider availability.

## Diagnose a speech service outage

For direct audio turns, check the execution error and the selected profiles before retrying.

- **Caller synthesis failed.** Check the voice service, model access and voice ID. A caller line in the transcript records intended input. It does not prove the agent heard the line.
- **Reply transcription failed.** Check the recognizer and its access to the model. The agent may have answered and performed actions already. Check its logs before repeating the call. Studio cannot recover missing speech by rejudging the saved events.

These messages identify failed HTTP requests during a turn. An unreadable greeting can be marked unavailable separately. A Pipecat pipeline error, invalid audio, local device error or provider disconnect can still produce a general session error. The audio worker suppresses diagnostic output that can contain private URLs. Use a fictional test and inspect the selected service's logs on its own host.
