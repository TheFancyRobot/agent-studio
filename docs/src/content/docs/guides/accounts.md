---
title: Save a provider account
description: Connect Vapi, Retell, ElevenLabs Agents or OpenAI Realtime and choose a target for each test.
sidebar:
  order: 4
---

For model connections, see [Configure integrations](/agent-studio/guides/settings/).

Save a test account once to reuse it across restarts. You can test Vapi assistants and squads, Retell chat and [Retell web calls](/agent-studio/guides/retell/), [ElevenLabs Agents](/agent-studio/guides/elevenlabs/) and [OpenAI Realtime](/agent-studio/guides/realtime/). For temporary credentials, see [server environment profiles](/agent-studio/guides/connect/#use-separate-hosted-accounts).

:::caution[Use a trusted workstation]
Every local client with access to Studio can use configured targets and change accounts. Test runs can incur charges and trigger real tools. Choose isolated test agents. Keep private keys out of scenarios, command arguments, chat, terminal output and screenshots.
:::

## Add an account

1. [Start Studio](/agent-studio/guides/quickstart/). Open **Settings → Integrations → Provider accounts**. If the workspace uses plaintext history, [encrypt it first](/agent-studio/guides/encryption/#encrypt-an-existing-workspace).
2. Select **Add account**. Choose the provider and a public profile name such as `qa`. Start with a lowercase letter and use up to 32 lowercase letters, digits or underscores. The name `default` is reserved. Use a different name for each environment.
3. Enter the private API key. For [Vapi voice](/agent-studio/guides/vapi/) or [Retell voice](/agent-studio/guides/retell/), select **Enable voice calls**. ElevenLabs Agents and OpenAI Realtime are voice only. For Realtime, select **Load models**, choose a model and voice, then enter the instructions for the session. You can finish speech setup after saving.
4. Select **Verify and save**. Studio reads the accessible [Vapi assistants](https://docs.vapi.ai/api-reference/assistants/list), [Vapi squads](https://docs.vapi.ai/api-reference/squads/list), [Retell agents](https://docs.retellai.com/api-references/list-agents), [ElevenLabs agents](https://elevenlabs.io/docs/api-reference/agents/list) or [OpenAI models](https://developers.openai.com/api/reference/resources/models/methods/list/). For Vapi, Studio takes the organization from the provider response. For Realtime, Studio checks the selected model and saves one target per profile. Discovery opens no chat or call.
5. Choose **Back to workspace**. If you have no tests, choose **Create scenario** and [save one](/agent-studio/guides/write-a-test/). In **Test setup → Target**, pick an assistant, squad, agent or model by name under its account. Review the target's tools and whether you chose **Chat** or **Voice** before running.

**Catalog checked** shows when Studio last read the provider’s target list. Check chat and voice separately. If voice is unavailable, follow the account links to configure missing speech roles and review the warnings at the top of Settings. If the default voice setup is incomplete, follow the link for the missing key or review the local transcription prompt. You must approve installation separately. A saved configuration alone cannot confirm that a call will succeed.

If you see a save or removal receipt and a refresh warning together, choose **Refresh status**. This rereads the workspace without submitting your key or repeating the change. **Refresh targets** in Test setup contacts the provider again.

## Switch or refresh targets

Change **Target** for the next run without editing the account or the scenario. In the suite dialog, choose **Target override** to run all members against one target. **Use scenario defaults** keeps each member's saved target.

Check the provider profile, agent name and chat or voice mode together. Two profiles may both contain a “Booking desk”. Within a profile, check **Assistant** or **Squad** and the short target ID when available. For discovered targets, new runs record the profile and label at launch. Older history can show the original target key beside its label. Refreshing or removing an account never relabels a previous run.

Studio saves the target list with the account so it is available after restart. Choose **Refresh targets** in **Test setup** to load provider changes. For older accounts without a saved list, Studio tries discovery when you open the workspace.

Refreshing the list alone leaves **Run test** available if your selected target is still ready. If the target disappears, choose another for the run or edit the scenario to change its default. If someone saves or removes an account while test setup is open, [review the updated setup](/agent-studio/guides/quickstart/#check-a-launch) before running.

Keys and discovered targets use the workspace's [storage policy](/agent-studio/guides/encryption/). Encryption is the default. Prefixes such as `vapi.qa` and `retell.qa` on older scenarios and explicit environment profiles keep their existing meaning. For automation, read the exact current target key from `project`.

## Replace or remove

One Vapi organization is enough. If you use more than one, give each a distinct profile name. Once Studio knows a saved profile’s organization, it rejects a different organization during replacement, even when a CLI, MCP or REST client supplies explicit target IDs. If you see an organization mismatch, check the key and the selected profile. Use **Add account** for another organization.

Avoid deleting and reusing a profile name or setting a server override to switch organizations. Older scenarios can refer to a short target name such as `vapi.qa`. They could then send their next test to the new account.

- For rotation, create a replacement key with the provider. Select **Manage**, enter the new key and confirm the voice setting. If you are changing only the voice setting, leave the key blank to keep it. Verify and save, then revoke the old key with the provider. A failed verification leaves the old account in place.
- Select **Remove** to review which scenario defaults and suites use the account. Focus moves to **Cancel**. Press **Enter** to cancel and return to the account, or **Tab** to reach **Remove account**. Both buttons have a screen reader description with the affected counts or an explanation of why a server connection will stay active.
- Confirm **Remove account** to delete the workspace copy. This preserves existing evidence and YAML. Update scenarios that still use the removed target. The provider key stays valid until you revoke it with the provider. A restored backup can contain older credentials.
- Wait for runs using the account to finish before making changes. If another client updated the account, reload the list and review the latest settings before submitting again.

## Automate setup

Start the server with an encrypted workspace. In the **client** process, supply the variables for the chosen provider through a secret manager. These examples use the profile name `qa`.

| Provider argument | Private client environment |
| --- | --- |
| `vapi` | `STUDIO_VAPI_QA_KEY`. Omit target IDs for discovery |
| `retell` | `STUDIO_RETELL_QA_KEY`. Omit the agent ID for discovery |
| `elevenlabs` | `STUDIO_ELEVENLABS_QA_KEY` |
| `openai-realtime` | `STUDIO_OPENAI_REALTIME_QA_KEY`, `STUDIO_OPENAI_REALTIME_QA_MODEL`, `STUDIO_OPENAI_REALTIME_QA_OUTPUT_VOICE` and `STUDIO_OPENAI_REALTIME_QA_INSTRUCTIONS` |

For example, replace `vapi` below with your provider argument. Only Vapi and Retell need `--voice` to enable voice alongside chat.

```sh
.venv/bin/agent-studio save_account vapi qa
.venv/bin/agent-studio project
```

Read the matching entry in `accounts` and use the key from `targets` to launch. To replace the account, use `save_account vapi qa --revision ACCOUNT_REVISION` with the new client environment. For Vapi and Retell, include `--voice` on each save that should enable live calls. Use `refresh_account vapi qa ACCOUNT_REVISION` to update the target list or `remove_account vapi qa ACCOUNT_REVISION` to disconnect. Read the account revision again after saving or refreshing. Use `project.accounts[].revision` from the row matching both provider and name. A stale value leaves the account intact. Removal deletes Studio’s stored copy. Revoke the provider key separately at the provider. The YAML revision is separate.

MCP exposes `project`, `save_account`, `refresh_account` and `remove_account`. Pass `provider`, `name` and the current `revision` for changes to an existing account. For Vapi or Retell, set `voice` to true on save for live calls. Only grant a trusted MCP process the environment profiles it should be able to import. Restart the MCP client after changing its environment.

For REST, use the loopback server with JSON. Build the request in memory from your secret manager. Avoid logging request bodies.

| Method and route | Input or result |
| --- | --- |
| GET /api/project | Read `encrypted`, `accounts` and `targets` with public display names. Uses the saved list |
| POST /api/accounts | Send `provider` from the table, `name` and `key`. For Vapi and Retell set `voice` to true to opt into web calls. For OpenAI Realtime also send `model`, `output_voice` and `instructions`. Include `revision` for replacement. Omit `key` or Realtime `instructions` to retain the saved value. Returns the public entry |
| POST /api/accounts/realtime-models | Send either a new `key` or an `account` object containing `provider` set to `openai-realtime`, `name` and current `revision`. Returns matching models without saving changes |
| POST /api/accounts/refresh | Send `provider`, `name` and `revision`. Rechecks the provider and returns the updated public entry |
| POST /api/accounts/remove | Send only `provider`, `name` and `revision`. Expect `{"removed":true}` |

## Troubleshooting

- **No ElevenLabs agents** — check the key’s access to active agents. Restore access or choose another profile and refresh targets. A public agent ID without a key still works with the [server configuration](/agent-studio/guides/elevenlabs/#use-a-server-configured-agent).
- **Realtime model unavailable** — allow model listing on the project key, reload models and choose an available speech-to-speech model. A rejected replacement leaves the original profile in place.

- **Retell saved with no targets** — Studio looks for active chat agents by default. For a voice-only account choose **Manage**, leave the key blank, select **Enable voice calls** and save. [Check Retell voice setup](/agent-studio/guides/retell/#enable-voice-calls) if you still see no targets.
- **Could not list provider targets** — check that the private key can read the intended account. Older Studio versions sent a channel filter without the required type that Retell can reject even with a valid key. Update Studio and restart the server to load the fix. Adding a key in Settings on the updated server needs no restart.
- **Server connection active · Saved copy inactive** — a profile in the server’s `STUDIO_VAPI_PROFILES` or `STUDIO_RETELL_PROFILES` takes precedence over the entire saved profile of the same provider and name. IDs and keys never mix between sources. Remove the server override and restart to use the saved account again. Removing the saved copy leaves the override active.
- **Voice calls unavailable** — Studio saves the verified account and keeps its chat targets available. Check the warning at the top of Settings. Configure any missing [speech roles](/agent-studio/guides/settings/#connect-speech-and-an-agent) and watch the warning update after each save. Install any missing extras and restart Studio. Retell web calls require both `voice` and `retell`. The voice checkbox applies to Vapi and Retell. `STUDIO_VAPI_VOICE_PROFILES` applies to server environment profiles.
