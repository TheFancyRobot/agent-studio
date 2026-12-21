---
title: Configure integrations
description: Choose models, speech services and provider accounts from Settings on a running local workspace.
sidebar:
  order: 1
---

[Start Studio](/agent-studio/guides/quickstart/) and select **Settings → Integrations**. On a narrow screen, use the settings icon next to Docs. The storage indicator at the top opens **Security**. Make changes between runs. Select **Back to workspace** or press Escape to return.

## Try a local model

1. Start your own Ollama service on this machine. Copy an installed model tag from `ollama list`.
2. Next to **Chat target**, select **Configure**. Choose **Ollama**, paste the tag into **Model ID** and select **Save integration**. Studio uses `http://127.0.0.1:11434/v1`. No key is needed.
3. Return to the workspace. Choose **chat** under **Target**, select **Interactive** and start a session. Send a short question and check the reply in the transcript. End the session.
4. Repeat the setup for **Simulated caller** to generate turns from a persona, or **Judge** to grade rubric checks. Review which provider will receive each conversation before running it.

For another local OpenAI-compatible service, enter its base address using `http://127.0.0.1:PORT` with an optional `/v1`. Only connect to services you trust. Studio does not download models. Saving applies the settings immediately but makes no inference request. A successful save does not verify provider access.

## Connect speech and an agent

- Set **Caller voice** to synthesize caller text and **Reply transcription** to recognize replies. Choose an installed Apple voice or locale on macOS, a loopback Wyoming service, a local compatible service, Deepgram or ElevenLabs. OpenAI is also available for transcription. See [speech prerequisites and examples](/agent-studio/guides/speech-profiles/).
- For Deepgram synthesis, enter the voice model as the model ID. For ElevenLabs synthesis, provide both the model and voice IDs. For Wyoming, use the actual bridge address, such as `wyoming://127.0.0.1:10300`.
- Install the voice extra for audio targets. Under **Provider accounts**, [add a test Vapi or Retell account](/agent-studio/guides/accounts/). For Vapi, select **Enable voice calls** after setting both speech roles. **Verify and save** makes a read-only provider request. Starting a call can cost money and trigger tools.

## Use a hosted model

Choose an [inference preset](/agent-studio/guides/inference/), enter a model ID and a dedicated test key. Azure OpenAI needs the resource name and deployment name. Bedrock needs a region. Synthetic uses the full `hf:` model ID. Changing providers clears the key field. Model IDs, provider labels and voice names appear in project metadata and evidence. Never put secrets in those fields.

**Managed by server** means environment settings or a configured target plugin take precedence. The saved settings stay inactive while that override exists. To return control to Settings, stop Studio, remove the relevant role variables from the server environment and restart. Use [server configuration](/agent-studio/guides/connect/) for transport endpoints, additional named speech profiles, plugins or custom remote URLs. A server preset using [workspace keys](/agent-studio/guides/inference-keys/) has separate key controls below the role list.

## Manage access

Use **Manage** to replace a role or confirm removal. Re-enter any key you want to keep. Studio does not display saved secrets. Removing a speech role can make a voice target unavailable until both roles are configured again. If a server transport requires the role, remove that transport configuration before removing the role. Removing credentials preserves past runs. Revoke old keys with the provider.

New workspaces use a [startup passphrase](/agent-studio/guides/encryption/). Anyone who can reach the unlocked local service can change settings or run tests using its credentials. Never expose that service on a shared network. For a disposable unencrypted lab, review the [plaintext opt-in](/agent-studio/guides/encryption/#plaintext-labs) before saving anything sensitive.

If a restored workspace reports **Apple recognition unavailable**, check the macOS Command Line Tools or replace **Reply transcription** with a compatible local service. Studio blocks affected launches until recognition is available.

The browser includes the current `integration_revision` from `GET /api/project` when posting a run. API callers can include it to reject a new launch if the provider configuration changed. Identical retries with an existing request key still return the original IDs. If settings changed in another tab, reload and review the current role before trying again. If the service is unreachable, check whether the save succeeded before resubmitting. To change the starting view or theme, open **Settings → Preferences**. Inspect backend extensions under **Settings → Plugins**.
