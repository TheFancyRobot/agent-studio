# Delivery and verification

The current preview is for a single trusted workstation. The [quickstart](docs/src/content/docs/guides/quickstart.md) exercises the local evaluation path. Treat a fixture test as proof of the client contract only. A live integration needs a designated test account, observed evidence and a check for unintended side effects.

| Area | Implemented in the preview | Remaining verification or implementation |
| --- | --- | --- |
| Foundation | SHA-256 Git, searchable Pages guides, versioned YAML, target SDK, independent install test | Broader extension points for inference, judges, storage and reporters, compatibility tooling, UI extensions later |
| Local runs | Web, CLI, REST, stdio MCP, live snapshots, SQLite, scripted and manual sessions, model judge | Live verification with production-like speech services, richer diagnostics and exports |
| Voice | Pipecat text and synthesized caller input, macOS and compatible HTTP synthesis, two-way Pipecat speech with compatible HTTP or Deepgram recognition, [local Wyoming synthesis and recognition](docs/src/content/docs/guides/speech-profiles.md#use-local-wyoming-services), [per-attempt call audio](docs/src/content/docs/guides/connect.md#review-call-audio) | Microphone, interruptions, muting, partial recognition, native macOS recognition, Apple bridge verification and a later mobile companion |
| Hosted targets | Vapi and Retell chat adapters with HTTP fixtures | Provider account scoping, live assistants and squads, direct audio, LiveKit, ElevenLabs, generic WebSocket, Twilio, Telnyx, OpenAI Realtime and Deepgram |
| Evals | Form and YAML, suites, bounded caller simulation, citations, repetitions, thresholds, critical checks, versioned rejudging | Tool substitution hooks, datasets, broader metrics, calibration, triage and regression reports |
| Inference | Bring your own OpenAI-compatible chat, caller, judge and speech endpoints, [per-run STT/TTS profiles](docs/src/content/docs/guides/speech-profiles.md) | Pipecat provider coverage, Synthetic and major cloud provider validation |
| Verification | Change tags, suggested comparison runs, version-specific pins and criterion differences | Full change workspace, GitHub issues and PR links, check reporting, automation, configurable incomplete-run and merge policies |
| Self-hosting | Local service only | Organization, project and environment isolation, scoped service accounts, granular roles, shared workers and evidence, audit and policy-controlled sharing |

Keep voice tests independent of a provider's testing infrastructure. Integrate chat and functional agents through the same evaluation semantics. For each increment, verify the same workflow across interfaces, document supported evidence and failure states, and update the guides in the same PR. Do not enable team exposure of the local server.

For Wyoming, each speech segment owns its TCP connection. Abort a failed or cancelled exchange so a server that stops reading cannot delay worker shutdown while pending audio drains.

Recording is an explicit launch option for two-way Pipecat tests. Record pending ownership in SQLite before opening a private WAV. The isolated Pipecat worker mixes caller and bot audio through an inherited file descriptor. Restart recovery unlinks pending audio. A surviving worker can finish writing through its descriptor without recreating the file. Publish only a completed attempt’s WAV after a clean worker exit. Store files separately so snapshots, comparisons and model prompts stay small and deleting a recording preserves the original grade. Check file availability when reading a snapshot so a moved WAV can be restored without changing recorded history.
