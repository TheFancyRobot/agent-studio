---
title: Save an inference key
description: Give a speech profile, judge, simulated caller or chat target its own encrypted credential and rotate it without editing a scenario.
sidebar:
  order: 5
---

To set up a role entirely in the browser, [configure integrations](/agent-studio/guides/settings/). The instructions below are for a server-managed preset with a separately saved key.

Use this option for [OpenAI, Anthropic, Synthetic, Gemini, Azure OpenAI or Amazon Bedrock presets](/agent-studio/guides/inference/). Configure each role separately. Studio saves keys in the [encrypted workspace](/agent-studio/guides/encryption/). No account is required for local Ollama. For hosted speech, [save a speech key](#save-a-speech-key). Custom URLs and plugins keep their existing configuration.

## Enable the judge

1. Stop Studio. Use an encrypted workspace. Select the provider and model **on the server**. For example, replace `your-model-id` with a Gemini model your test account can access.

```sh
unset STUDIO_JUDGE_KEY
export STUDIO_JUDGE_KEY_SOURCE=workspace
export STUDIO_JUDGE_URL=gemini
export STUDIO_JUDGE_MODEL=your-model-id
.venv/bin/agent-studio serve ../booking-lab
```

2. Open **Settings → Integrations**. In the **Judge** row, find **Judge inference key**. Confirm the provider and model, then select **Add key**. Enter a dedicated test key and choose **Save key**. For the chat target or simulated caller, replace `JUDGE` in all four variable names with `TARGET` or `CALLER`.
3. Expect **Saved · Access not verified**. Studio makes no request when saving. To verify access, run one short fictional scenario that uses the selected role and inspect the result. The provider can receive the prompt and evidence and may charge for the request.
4. Restart with the same server settings to reuse the key. Studio never returns the saved value. A role without a matching key stays unavailable.

:::caution[Use a trusted workstation]
Everyone who can access this local server can run configured models and change stored keys. Limit access to the server, plugins, workspace backups and client environment. Keep credentials out of YAML, command arguments, model IDs, screenshots and chat. Use a test account with usage limits.
:::

## Save a speech key

Use a separate credential for each [caller voice or reply transcription profile](/agent-studio/guides/speech-profiles/). Studio accepts Deepgram and ElevenLabs for either role and OpenAI for [reply transcription](/agent-studio/guides/speech-profiles/#transcribe-replies-with-a-hosted-service). Keys bind to the role, profile name and provider. Changing the model or voice on that provider keeps the key active. Custom URLs, Apple, Wyoming and the Deepgram Voice Agent connection itself do not use these keys.

For example, with an encrypted workspace and an existing audio target, add an optional Deepgram voice called `aura`. Keep your local default voice configured. If you already have named profiles, append `aura` to their list.

```sh
export STUDIO_TTS_PROFILES=aura
export STUDIO_TTS_AURA_URL=deepgram
export STUDIO_TTS_AURA_MODEL=aura-2-thalia-en
export STUDIO_TTS_AURA_KEY_SOURCE=workspace
unset STUDIO_TTS_AURA_KEY STUDIO_TTS_AURA_VOICE
.venv/bin/agent-studio serve ../booking-lab
```

1. Open **Settings → Integrations → Caller voice · aura**. Confirm the model and provider, then add the key. To configure reply transcription, use the `STUDIO_STT_` prefix with a recognition model such as `nova-3`.
2. Select the profile on a test. A missing key blocks the entire launch before any call starts. Choose another profile or select **Add key in Settings** to open the matching key field. After saving, choose **Back to workspace** and review the selected target and speech profiles. If the preset changed providers, review the inactive key first. Saving never calls the provider. Running sends caller text or reply audio to the selected service and may incur charges.
3. For automation, use `tts.aura` or `stt.aura` as the role. In a separate client environment, set `STUDIO_TTS_AURA_URL=deepgram` and inject `STUDIO_TTS_AURA_KEY`. Run `agent-studio save_inference_key tts.aura` or use the same MCP tool. Look up `inference_keys["tts.aura"]` for its revision.

For the default profile, omit the profile segment in environment names, for example `STUDIO_STT_KEY_SOURCE=workspace`. Use `stt.default` or `tts.default` in commands. The selected worker receives only the keys for its speech profiles. Remove a retired profile’s key in Settings → Integrations and revoke it with the provider.

## Rotate or remove a key

Wait for active runs and grading to finish. Choose **Replace key** and supply the new value. Use **Remove key** and **Confirm removal** to delete the saved copy. Run history stays available. Revoke the old key separately at the provider. Backups can still contain older credentials.

- Changing the provider, Azure resource or AWS region leaves the previous key inactive. Remove it before saving another. Changing the model under the same preset reuses the key.
- To switch to environment credentials, unset the role’s `KEY_SOURCE` setting, inject its `KEY` in the server environment and restart. This leaves the saved key inactive. Deleting the inactive key does not change the environment override. Setting a server key and choosing workspace storage at the same time prevents startup.
- If Studio confirms a key change but cannot reload its status, choose **Refresh status**. This only reads the project. If the save itself failed, correct the error and submit the form again.
- If Studio reports a stale revision, reload Settings → Integrations and check the current provider before making another change.

## CLI, MCP and REST

Use a separate client process with the same role URL and a role key injected by a secret manager. For the example, supply `STUDIO_JUDGE_URL=gemini` and `STUDIO_JUDGE_KEY` to **the client only**. The MCP process can import any supported role credentials it inherits, so limit its environment. Never pass secrets as MCP arguments.

```sh
agent-studio save_inference_key judge
agent-studio project
```

Read `inference_keys.judge` from the project response. Use its current `revision` for replacement or deletion. After replacement, fetch the new revision.

```sh
agent-studio save_inference_key judge --revision CURRENT_REVISION
agent-studio remove_inference_key judge gemini NEW_REVISION
```

The MCP tools have the same names. For REST, submit JSON to `POST /api/inference-keys` with `role` (`judge`, `caller`, `target`, `tts.<profile>` or `stt.<profile>`), `provider` (the exact server preset), `key` and, when replacing, `revision`. Use `POST /api/inference-keys/remove` with `role`, the `saved_provider` value as `provider`, and `revision`. Suppress request logging in your client. No endpoint returns the secret.
