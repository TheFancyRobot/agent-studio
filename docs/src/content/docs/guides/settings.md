---
title: Configure integrations
description: Choose models, speech services and provider accounts from Settings on a running local workspace.
sidebar:
  order: 1
---

[Start Studio](/agent-studio/guides/quickstart/) and select **Settings → Integrations**. On a narrow screen, use the settings icon next to Docs. The storage indicator at the top opens **Security**. Make changes between runs. Select **Back to workspace** or press Escape to return.

A warning at the top of Settings describes missing requirements for saved connections. When credential storage is enabled, **Integrations** shows missing or inactive inference keys in the matching role instead. Other sections keep them in the top warning. Studio checks them when you open Settings and after each change. Editing a draft leaves the warning unchanged. These local checks do not send keys, list models or start calls. For automation, `GET /api/project?settings=true` rechecks local dependencies and returns the messages in `settings_issues`.

## Try a local model

1. Start Ollama on this machine with at least one installed model.
2. Next to **Chat target**, select **Configure**. Choose **Ollama**, select **Load models** and pick an installed model from **Model**. Select **Save integration**. Studio uses `http://127.0.0.1:11434/v1` without a key.
3. Return to the workspace and open a scenario. If the workspace is empty, [create a scenario](/agent-studio/guides/write-a-test/) first. Choose **chat** under **Target**, select **Interactive** and start a session. Send a short question and check the reply in the transcript. End the session.
4. Repeat the setup for **Simulated caller** to generate turns from a persona, or **Judge** to grade rubric checks. Review which provider will receive each conversation before running it.

## Connect an OpenAI-compatible endpoint

1. Configure **Chat target**, **Simulated caller** or **Judge** and choose **OpenAI-compatible endpoint**.
2. Enter the service's **Base URL** as seen from the machine running Studio. Use its IP address or hostname and include any API prefix. For example, use `http://10.0.0.42:8011/v1` or `https://models.example.org/inference/v1`. Omit the final `/chat/completions` route.
3. Check the destination and add an **API key** if the service requires one. Select **Load models** and choose a model, or enter a **Model ID** directly. Select **Save integration**, then run a fictional test using that role to verify access.

Studio lists models at the base URL plus `/models`. HTTP sends API keys and test data without transport encryption. Use a service you trust and check that the Studio machine can reach it if lookup fails.

## Connect speech and an agent

- Set **Caller voice** to synthesize caller text and **Reply transcription** to recognize replies. Choose an installed Apple voice or locale on macOS, a loopback Wyoming service, an OpenAI-compatible endpoint, Deepgram or ElevenLabs. OpenAI is also available for transcription. See [speech prerequisites and examples](/agent-studio/guides/speech-profiles/).
- For hosted or compatible speech services, select **Load models** or enter a **Model ID** directly. For Deepgram synthesis, choose the model that corresponds to the voice. For ElevenLabs and compatible synthesis endpoints, choose a model and enter the separate **Voice ID**. For Apple recognition, set **Locale** when needed. For Wyoming, leave **Model name** blank unless your service requires it. Enter the actual bridge address, such as `wyoming://127.0.0.1:10300`.
- Save a Wyoming transcription address even if the service is offline. For a dedicated, unused port, choose **Install and start** to approve [local Faster Whisper setup](/agent-studio/guides/speech-profiles/#start-faster-whisper-with-studio), or **Not now** to keep the address without downloads. Studio reuses a service that advertises an installed Wyoming recognizer and starts an installed helper on future launches.
- Install the voice extra for audio targets. Under **Provider accounts**, [add a test account](/agent-studio/guides/accounts/). For Vapi or Retell choose **Enable voice calls**. [ElevenLabs Agents](/agent-studio/guides/elevenlabs/) and [OpenAI Realtime](/agent-studio/guides/realtime/) use voice by default. You can save a profile before configuring speech. **Verify and save** reads the provider catalog. Discovered chat targets remain available while you finish speech setup. Save each missing role to update the warning and enable eligible voice targets. Starting a call can cost money and trigger tools.

## Use a hosted model

Choose an [inference preset](/agent-studio/guides/inference/) and enter a dedicated test key. Include a resource name for Azure OpenAI or a region for Bedrock. Check the destination and select **Load models**, or enter a model ID directly. For Azure, enter the **Deployment name** instead. Open **Model** and type a name or ID to filter the visible choices. The list shows the match count and current selection. Use the arrow keys and Enter to choose, or Escape to keep the previous selection. Only **Save integration** applies the change. Use **Refresh model list** after changing models at the provider or **Retry model list** after a failed lookup.

If the provider returns no models or the key lacks list access, enter the model ID directly. You can also use **Enter model ID manually** to enter an ID absent from the list. Azure OpenAI needs the deployment name from Azure because its resource key cannot use the [Azure Resource Manager deployment list](https://learn.microsoft.com/en-us/rest/api/aiservices/accountmanagement/deployments/list).

Typing, reopening a saved role and cancelling do not start a lookup. Loading, refreshing or retrying the list sends a read-only request to the selected provider using the entered or retained API key, if any. It sends no prompts, runs no inference and saves no settings. The list shows what the provider reports. Test the selected model to verify it can perform the role. Model IDs, base URLs, provider labels and voice names can appear in project metadata. Use the key field for credentials.

**Managed by server** means environment settings or a configured target plugin take precedence. Compare the active server details with any inactive saved settings. **Remove inactive settings** deletes only the workspace copy. The server connection stays active.

To return control to Settings, stop Studio and remove the role’s environment variables. For **Chat target**, also remove `chat` from `STUDIO_PLUGINS` if listed. Keep the other plugin names. Restart Studio and check the role under **Settings → Integrations**. Use [server configuration](/agent-studio/guides/connect/) for transport endpoints, additional named speech profiles or plugins. A server preset using [workspace keys](/agent-studio/guides/inference-keys/) has its key controls in the matching role.

## Manage access

Edit one integration, account or preset key at a time. If you switch away with unsaved edits, choose **Stay** to keep working or **Discard changes** to clear the form. Wait for a pending save to finish. If the provider rejects it, correct the highlighted error and retry. If the save succeeded but the list could not be refreshed, use **Refresh status** to read the saved settings again.

Use **Manage** to change a role or confirm removal. Leave the key field blank to keep the saved key for the same provider and endpoint. A different provider, address or region clears the key. For a compatible endpoint that no longer needs a key, select **Remove saved API key** and save. Removing a speech role can make a voice target unavailable until both roles are configured again. If a server transport requires the role, remove that transport configuration before removing the role. Removing credentials preserves past runs. Revoke old keys with the provider.

Choose **Open** in the [workspace menu](/agent-studio/guides/workspaces/#open-and-switch-workspaces) to set up a [startup passphrase](/agent-studio/guides/encryption/) for a new checkout. Under **Security**, check the storage mode or disable the [terminal keychain prompt](/agent-studio/guides/encryption/#remember-a-passphrase) for this workspace. Existing saved passphrases keep working. Anyone who can reach the unlocked local service can change settings or run tests using its credentials. Never expose that service on a shared network. For a disposable unencrypted lab, review the [plaintext opt-in](/agent-studio/guides/encryption/#plaintext-labs) before saving anything sensitive.

If a restored workspace reports **Apple recognition unavailable**, check the macOS Command Line Tools or replace **Reply transcription** with a compatible local service. Studio blocks affected launches until recognition is available.

The browser includes the current `integration_revision` from `GET /api/project` when posting a run. API callers can include it to reject a new launch if the provider configuration changed. Identical retries with an existing request key still return the original IDs. If settings changed in another tab, reload and review the current role before trying again. If the service is unreachable, check whether the save succeeded before resubmitting. To change the starting view or theme, open **Settings → Preferences**. Inspect backend extensions under **Settings → Plugins**.

For REST, `POST /api/integrations/models` takes `role`, `provider` and an optional `key`. Use the endpoint URL or the complete preset string, for example `bedrock:us-west-2`. To use a saved key, send its exact integration `revision` and `use_saved_key: true` with a blank `key`. The response contains `models` with `id` and `name`, and a `status` of `available`, `unsupported` or `needs_key`. A failed request returns a diagnostic. This operation saves no configuration. Use the selected ID with `POST /api/integrations` and pass the same `use_saved_key` flag and revision to retain that key on save.
