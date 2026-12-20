---
title: Save an inference key
description: Give the judge, simulated caller or chat target its own encrypted credential and rotate it without editing a scenario.
sidebar:
  order: 5
---

Use this option for [Synthetic, Gemini, Azure OpenAI or Amazon Bedrock presets](/agent-studio/guides/inference/). Configure each role separately. Studio saves keys in the [encrypted workspace](/agent-studio/guides/encryption/). No account is required for local Ollama. Custom URLs, plugins and speech services keep their existing configuration.

## Enable the judge

1. Stop Studio. Use an encrypted workspace. Select the provider and model **on the server**. For example, replace `your-model-id` with a Gemini model your test account can access.

```sh
unset STUDIO_JUDGE_KEY
export STUDIO_JUDGE_KEY_SOURCE=workspace
export STUDIO_JUDGE_URL=gemini
export STUDIO_JUDGE_MODEL=your-model-id
.venv/bin/agent-studio serve ../booking-lab
```

2. Open **Preferences**. Under **Judge inference key**, confirm the provider and model, then select **Add key**. Enter a dedicated test key and choose **Save key**. For the chat target or simulated caller, replace `JUDGE` in all four variable names with `TARGET` or `CALLER`.
3. Expect **Saved · Access not verified**. Studio makes no request when saving. To verify access, run one short fictional scenario that uses the selected role and inspect the result. The provider can receive the prompt and evidence and may charge for the request.
4. Restart with the same server settings to reuse the key. Studio never returns the saved value. A role without a matching key stays unavailable.

:::caution[Use a trusted workstation]
Everyone who can access this local server can run configured models and change stored keys. Limit access to the server, plugins, workspace backups and client environment. Keep credentials out of YAML, command arguments, model IDs, screenshots and chat. Use a test account with usage limits.
:::

## Rotate or remove a key

Wait for active runs and grading to finish. Choose **Replace key** and supply the new value. Use **Remove key** and **Confirm removal** to delete the saved copy. Run history stays available. Revoke the old key separately at the provider. Backups can still contain older credentials.

- Changing the provider, Azure resource or AWS region leaves the previous key inactive. Remove it before saving another. Changing the model under the same preset reuses the key.
- To switch to environment credentials, unset the role’s `KEY_SOURCE` setting, inject its `KEY` in the server environment and restart. This leaves the saved key inactive. Deleting the inactive key does not change the environment override. Setting a server key and choosing workspace storage at the same time prevents startup.
- If Studio confirms a key change but cannot reload its status, choose **Refresh status**. This only reads the project. If the save itself failed, correct the error and submit the form again.
- If Studio reports a stale revision, reload Preferences and check the current provider before making another change.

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

The MCP tools have the same names. For REST, submit JSON to `POST /api/inference-keys` with `role` (`judge`, `caller` or `target`), `provider` (the exact server preset), `key` and, when replacing, `revision`. Use `POST /api/inference-keys/remove` with `role`, the `saved_provider` value as `provider`, and `revision`. Suppress request logging in your client. No endpoint returns the secret.
