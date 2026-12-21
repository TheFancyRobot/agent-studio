---
title: Save a provider account
description: Verify, replace and remove Vapi and Retell credentials in an encrypted workspace.
sidebar:
  order: 4
---

For model credentials, see [Save an inference key](/agent-studio/guides/inference-keys/).

Save a test account once to reuse it across restarts. This works for Vapi assistant and squad targets and Retell chat. For temporary credentials, use [server environment profiles](/agent-studio/guides/connect/#use-separate-hosted-accounts).

:::caution[Use a trusted workstation]
Every local client with access to Studio can use configured targets and change accounts. Test runs can incur charges and trigger real tools. Choose isolated test agents. Keep private keys out of scenarios, command arguments, chat, terminal output and screenshots.
:::

## Add an account

1. [Start Studio](/agent-studio/guides/quickstart/). Open **Settings → Integrations → Provider accounts**. If the workspace uses plaintext history, [encrypt it first](/agent-studio/guides/encryption/#encrypt-an-existing-workspace).
2. Select **Add account**. Choose the provider and a public profile name such as `qa`. Start with a lowercase letter and use up to 32 lowercase letters, digits or underscores. The name `default` is reserved. Use a different name for each environment.
3. Enter the private API key and the IDs shown below. For [Vapi voice](/agent-studio/guides/vapi/), install the voice extra, configure [both speech roles in Settings](/agent-studio/guides/settings/#connect-speech-and-an-agent) and select **Enable voice calls**. Voice is off by default.
4. Select **Verify and save**. Studio checks each supplied target with a read-only provider request. It opens no chat or call. The verification time records the last successful save. It does not guarantee future access, voice compatibility or squad handoffs.
5. Choose **Back to workspace**. Choose the new target under **Test setup**. Review the agent and tool settings before running a scenario.

| Provider | Required IDs | Targets for profile `qa` |
| --- | --- | --- |
| Vapi | Organization and at least one assistant or squad | `vapi.qa`, `vapi-squad.qa`. With voice enabled, `vapi-voice.qa` and `vapi-squad-voice.qa` |
| Retell | Chat agent | `retell.qa` |

Studio creates targets only for IDs you supply. It stores keys and IDs in the workspace database using its [storage policy](/agent-studio/guides/encryption/). Encryption is the default. The account list returns public labels, enabled targets and status. You cannot retrieve a saved key through Studio. Keep the originals in your secret manager.

## Replace or remove

- For rotation, create a replacement key with the provider. Select **Replace** and enter the new key and **all** IDs to keep. Confirm the voice setting. Verify and save, then revoke the old key with the provider. A failed verification leaves the old account in place.
- To disconnect Studio, select **Remove** and confirm **Remove account**. This preserves existing evidence and YAML. Update scenarios that still use the removed target. Remove or revoke the credential with the provider separately. A restored backup can contain older credentials.
- Wait for runs using the account to finish before making changes. If another client updated the account, reload the list and review the latest settings before submitting again.

## Automate setup

Start the server with an encrypted workspace. In the **client** process, inject the named profile variables using your secret manager. For `vapi.qa`, supply `STUDIO_VAPI_QA_KEY`, `STUDIO_VAPI_QA_ORG_ID` and at least one of `STUDIO_VAPI_QA_ASSISTANT_ID` or `STUDIO_VAPI_QA_SQUAD_ID`. For `retell.qa`, supply `STUDIO_RETELL_QA_KEY` and `STUDIO_RETELL_QA_AGENT_ID`.

```sh
.venv/bin/agent-studio save_account vapi qa
.venv/bin/agent-studio project
```

Read the matching entry in `accounts`. To replace it, use `save_account vapi qa --revision ACCOUNT_REVISION` with the new client environment. Include `--voice` on each save that should enable live calls. To remove it, use `remove_account vapi qa ACCOUNT_REVISION`. Use the account revision, which changes after each save. The YAML revision is separate.

MCP exposes `project`, `save_account` and `remove_account`. Pass `provider` and `name`, plus the current `revision` for replacements or removal. Set `voice` to true on save for live calls. Only grant a trusted MCP process the environment profiles it should be able to import. Restart the MCP client after changing its environment.

For REST, use the loopback server with JSON. Build the request in memory from your secret manager. Avoid logging request bodies.

| Method and route | Input or result |
| --- | --- |
| GET /api/project | Read `encrypted` and `accounts` |
| POST /api/accounts | Send `provider` (`vapi` or `retell`), `name` and `key`. For Vapi include `org_id`, `assistant_id` or `squad_id` or both, and optional `voice`. For Retell include `agent_id`. Include `revision` only for replacement. Returns the public entry |
| POST /api/accounts/remove | Send only `provider`, `name` and `revision`. Expect `{"removed":true}` |

## Troubleshooting

- **Cannot verify account** — check the IDs, organization, read access and connectivity. Use a private key. Studio rechecks named targets at run time.
- **Using environment settings** — a profile in the server’s `STUDIO_VAPI_PROFILES` or `STUDIO_RETELL_PROFILES` takes precedence over the entire saved profile of the same provider and name. IDs and keys never mix between sources. Remove the server override and restart to use the saved account again. Removing the saved copy leaves the override active.
- **Voice unavailable** — after a restart without both speech profiles or the voice extra, saved chat targets remain available. Restore the missing setup and restart. For a saved account, the checkbox controls voice. `STUDIO_VAPI_VOICE_PROFILES` applies to server environment profiles.
