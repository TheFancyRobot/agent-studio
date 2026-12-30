---
title: Review and deliver provider changes
description: Compare a commit with Vapi or ElevenLabs, import provider files, promote changes between organizations and reconcile interrupted deployments.
sidebar:
  order: 2
---

Start with a [mapped Git checkout](/agent-studio/guides/workspaces/). **Workspaces → Resources → Provider delivery** is off until you start the local service with a separate delivery policy. Saving a file, running an evaluation or switching branches never deploys an agent.

:::caution[Use an isolated test account first]
Anyone who can use this loopback service can exercise the permissions granted at startup, including updating live agents. Keep the machine, Git configuration and checkout private and trusted. Review prompts, permissions, tools, telephone destinations, URLs and data handling before enabling writes. A change to an active agent can affect real callers.
:::

## Connect a destination

1. Start with the [Vapi starter](/agent-studio/guides/workspaces/#choose-a-provider-starter) created with `--org sandbox`. Check the provider name and environment in `studio.config.yml`. Create a topic branch named `review/desk` and [commit](/agent-studio/guides/workspaces/#commit-selected-files) the reviewed files. Finish active runs. Keep the checkout clean.
2. In a private directory outside Git, create `delivery.yml` with permissions `0600`. Replace the absolute checkout path and the account ID below. For Vapi, `org` is the local directory name. `account` must be the actual organization ID from your test account.
3. Supply a dedicated, least-privilege key to the service process in `STUDIO_DELIVERY_SANDBOX` through your secret manager. Use a separate key for each organization. Never store the value in Git, the policy, a command argument or a scenario.

```yaml
version: 1
checkout: /home/operator/reception
targets:
  sandbox:
    type: vapi
    provider: vapi
    environment: dev
    org: sandbox
    account: replace-with-test-org-id
    mode: read
    branch: review/desk
    key_env: STUDIO_DELIVERY_SANDBOX
```

```sh
.venv/bin/ags open ../reception --delivery-policy "$HOME/.config/agent-studio/delivery.yml"
```

You can also pass `--delivery-policy` to `ags serve`. Choose **Provider delivery → Destination → sandbox**. Check the account, branch and permissions. A policy change requires restarting the service. Omitting the flag disables delivery. The mapping and the browser cannot add destinations or select a key.

| Mode | Available actions |
| --- | --- |
| `read` (default) | Compare and pull provider data into a reviewed local diff. No provider writes. |
| `direct` | Also deploy and reconcile. Requires an exact branch name and a key variable beginning with `STUDIO_DELIVERY_`. |
| `ci` | [Hand off through Git](#hand-off-through-git). Requires an exact branch and remote URL. Omit `key_env`. |

## Compare and pull Vapi files

Choose **Compare with provider → Preview changes**. Review the Git commit, remote IDs, dependencies and field changes. A missing ID means a possible create. A Vapi update leaves omitted top-level fields alone. Each supplied object or list replaces its previous contents, so review removed nested fields too. **Remote drift** marks a difference from the last locally recorded provider result. Studio tracks the last reviewed version separately for each provider mapping, environment and account. A new checkout has no baseline. Finish reconciling pending writes before using another target on the same account. If you tested an earlier build with account-wide history, finish its pending changes before upgrading and review a fresh pull for each environment afterward. Studio rechecks the organization at `https://api.vapi.ai` using existing resources. If none can establish its ID, confirm the organization and access in the Vapi dashboard first.

Use **Pull from provider** to review an import. Pull all types together to resolve dependencies, or pull referenced tools before assistants and assistants before squads. Check each diff before **Save pulled files**. This may replace formatting, comments and local content. It preserves local-only files. Commit the reviewed changes, then compare again.

- Studio reads [Vapi GitOps](https://docs.vapi.ai/config-as-code) YAML and Markdown assistants with YAML front matter, tools, squads, structured outputs, evals, simulation personalities, scenarios, tests and suites. It respects `resources/<org>/.vapi-ignore` patterns on resource paths without extensions. A `*` matches within one path segment, `?` matches one character within it and `**` can cross directories. Resolve references to ignored files first. Stock simulation personalities remain platform-managed. Promotion carries their global IDs across organizations without copying local stock files. Use the trusted upstream workflow for TypeScript or shared includes.
- Preserve [organization state](https://github.com/VapiAI/gitops/blob/8f2dbb7b5d74b9a1891eea3ed0c9fe8670f035eb/state/README.md). The current paths are `state/<org>/state.json` and `state/<org>/org.json`. Studio also updates existing `.vapi-state.<org>.json` and `resources/<org>/.vapi-org.json` in place. Use your Git client to review and commit hidden legacy files. Resolve mixed layouts before continuing.
- Local references use logical IDs such as `model.toolIds: [ticket]`. A pull can record a changed baseline even when the files already match. A pull can link a matching file and provider name. Check the proposed ID and resolve collisions explicitly. Restore missing IDs from a trusted commit before deploying. Never copy a state file to a different organization.
- To allow a reviewed tool endpoint, add an exact URL under the target’s `allowed_urls` list. Use `bindings: {credentials: {desk: credential-id}, phoneNumbers: {office: phone-id}}` to map logical aliases to approved account-local IDs. Tool parameters and structured outputs can declare JSON Schema properties named `url` or `token`. Studio checks defaults, constants and each example or enumerated value. For a URL field, allow every listed destination in the policy. Keep secret values, tokens and authentication headers out of files. Inspect diffs for sensitive text before sharing anything.

## Compare and pull ElevenLabs files

Create the [ElevenLabs starter](/agent-studio/guides/workspaces/#choose-a-provider-starter) or map an existing [ElevenLabs GitOps project](https://elevenlabs.io/docs/eleven-agents/customization/agents-as-code/gitops). Inspect `agents.json`, `tools.json`, `tests.json` and the configuration paths in each registry. Commit the reviewed files. Use a private policy like this one, replacing the checkout path and workspace ID.

```yaml
version: 1
checkout: /home/operator/appointments
targets:
  lab:
    type: elevenlabs
    provider: elevenlabs
    environment: dev
    account: replace-with-workspace-id
    mode: read
    key_env: STUDIO_DELIVERY_LAB
    branch: review/desk
```

Open the checkout with `--delivery-policy` as above. Grant the key access to [the workspace identity](https://elevenlabs.io/docs/api-reference/user/get) and the resources needed for the review. Studio compares `workspace_id` with `account` before reading agent data at `https://api.elevenlabs.io`. Keep separate workspace registries for separate accounts. Use `allowed_urls` for exact approved URLs. Use the trusted provider workflow for configurations requiring credentials, secret references, shareable tokens, mutual TLS bindings or authentication headers. Studio rejects these fields during delivery review. Remove any secrets from local files and rotate exposed credentials before retrying.

The [agent response](https://elevenlabs.io/docs/eleven-agents/api-reference/agents/get) can omit version information. You can pull and compare a primary agent without a registered branch ID or version. Studio requires verified branch and version IDs to update an existing agent or inspect a named branch.

**Git and agent branches are separate.** The `branch` above restricts the local Git branch. Omit `agent_branch` for primary agent configurations. To import an existing [named branch](https://elevenlabs.io/docs/api-reference/agents/branches/list), first pull the primary agents and commit their registries. Add `agent_branch: beta` to a second policy target for the same checkout and account. Reopen the service, select that target and pull **agents**. Review the branch name and ID, the new file and its registration under `branches.beta`. No branch is created at the provider. If a branch is missing, renamed or archived, check it at the provider and repair the registry before retrying.

- **Agents** show the selected branch and [provider version](https://elevenlabs.io/docs/api-reference/agents/get). Review the name, conversation configuration, platform settings, authored workflow and tags. Studio requests only authored workflow elements. An update retains the approved procedure versions. Resolve unversioned procedures at ElevenLabs before retrying. Manage agent archiving, evaluation criteria, data collection and shared analysis items there as well. Studio blocks changes to these settings because they can affect other branches or agents. For new dependencies, deliver the shared tool or test first, reconcile, then use its provider ID in the agent file.
- **Shared tools** show [dependent agents and branches](https://elevenlabs.io/docs/api-reference/tools/get-dependent-agents) reported by the provider, including restricted agent IDs when available. Studio supports client and webhook tools. [Webhook tools](https://elevenlabs.io/docs/api-reference/tools/create) can declare parameters named `url` or `token` in the path, query, request body or response body schema. Studio checks the endpoint and assigned values separately. Keep credentials out of defaults, enumerations and fixed values such as `constant_value`. For object and array declarations, Studio translates the CLI’s optional [`property_kind`](https://github.com/elevenlabs/cli/blob/ccbc3ddf0b2face5d736d78b61de143a57a9c15a/elevenlabs-types/src/types/object_json_schema_property_input.rs) to `type` for the API. Conflicting types stop the preview. Review the authored schema again if the provider returns a different definition. A pull lists skipped tools of other types. If a registered tool changes to an unsupported type, repair the registration before importing.
- **Shared tests** show visible active agents and branches that attach the test [directly or through a folder](https://elevenlabs.io/docs/changelog/2026/12/14). Studio reads the [test listing](https://elevenlabs.io/docs/api-reference/tests/list) and checks the parent folder for the full path if needed. An update preserves the parent folder. A changed path or set of affected branches requires a fresh review. If the path cannot be verified, check your access to the folders, tests and agents. Manage moves at ElevenLabs. Review uses outside this key’s visibility before updating a test. Native provider tests remain separate from Studio evaluations.

Use **Pull from provider** to preview local imports. Existing registered files keep their paths and formats. New files use JSON. TOML cannot represent null values, even inside nested objects. If a pull cannot preserve a value, convert the file to JSON, update its registry path and commit before retrying. Resolve duplicate IDs and ambiguous names before importing. Changes to the registry can invalidate an outstanding preview.

:::caution[Save unpublished agent drafts]
Updating an existing agent [discards the API user’s draft on that branch](https://elevenlabs.io/docs/eleven-agents/operate/versioning#committing-changes). Copy any work you want to keep before confirming. If you commit the draft at ElevenLabs, run a fresh comparison first.
:::

For a direct deployment, choose **one** resource type per review. Shared [tool configurations](https://elevenlabs.io/docs/api-reference/tools/update) and [tests](https://elevenlabs.io/docs/api-reference/tests/update) can affect other agents immediately, even when the selected agent branch is a preview. Check the diff for removed fields. A missing reference in the displayed list does not guarantee that a resource is unused.

## Deploy and reconcile

For an approved test destination, change `mode` to `direct` outside Git and reopen. Ensure nobody else is editing the provider or the checkout during this operation.

1. Select **Deploy committed resources** and preview. Inspect every proposed create and update, including references that receive IDs after creation. Confirm the account and commit. Studio repeats the comparison and checks each affected resource again. A stale preview requires a new review.
2. After sending, open **Provider delivery** again and choose the same destination. **Reconcile previous delivery** reads back the results, including IDs returned by the provider. Inspect additional provider fields in the diff. Confirmation accepts those additions only for this exact request and result. Review the result and choose **Record results** to update local state. Commit the state files and compare again. A successful comparison should show the intended resources as unchanged.
3. Verify the actual deployment in the provider dashboard. Use a separate [Vapi](/agent-studio/guides/vapi/) or [ElevenLabs](/agent-studio/guides/elevenlabs/) voice test only if calls are authorized. A Git commit alone cannot establish which version answered a call.

A provider can accept some changes before a timeout or failure. Studio keeps a private per-account record of the request, resource IDs and content hashes. To reconcile after a restart, reopen the same target, provider mapping, environment, Git branch, commit and ElevenLabs agent branch if selected. Renaming a target or pointing it at a different environment blocks recovery. Check the provider for late arrivals before clearing an unanswered request. If multiple results match, resolve the ambiguity at the provider. Fix unexpected results before continuing. Reconciliation sends no further writes. Only preview remaining changes after recording and committing the results. To undo a remote update, review the prior resource version as a new change. Studio never deletes provider resources automatically.

## Promote Vapi files

Map two Vapi environments under the same provider name. Bind each to its own account in the local policy. For this example the policy target `stage` uses a second environment with `org: staging`. Commit a [promotion file](https://github.com/VapiAI/gitops/blob/8f2dbb7b5d74b9a1891eea3ed0c9fe8670f035eb/docs/guides/promotion.md) named `promotion.yml` at the mapped provider root.

```yaml
version: 1
orgs:
  sandbox: {}
  staging:
    bindings:
      credentials: {default: bind}
      phoneNumbers: {default: omit, aliases: {office: bind}}
pipelines:
  desk:
    orgs: [sandbox, staging]
    resources: ["assistants/*"]
```

This example omits phone bindings except for `office`, which requires a staging binding if used. Studio blocks removing all selected files from an empty source without matching source state. Choose **stage → Promote Vapi files**, select **sandbox** as the source and enter `desk`. Check the copied assistants, referenced resources, binding omissions and any owned destination files proposed for removal. Promotion moves forward in the listed order. It updates local files only and leaves the destination’s IDs in place. Review and commit separately before deploying. Use the approved upstream workflow for gated promotions, other regions or provider deletions.

## Hand off through Git

For a CI destination set `mode: ci`, `branch: review/desk` and `remote: https://github.com/your-account/your-agents.git` in the target. Remove `key_env` and start the service with both `--delivery-policy FILE` and `--git-remote origin`. The URL must match the [configured Git remote](/agent-studio/guides/workspaces/#fetch-pull-or-push-a-branch).

Review the history, files, workflow and remote URL. **Push for CI** shows the branch and commit. Confirmation publishes the same branch by fast-forward or creates it. Inspect the build and deployment at the host. Studio stops at the push. The Git remote option separately enables Git transfers for the service. Enforce branch protection, approvals and deployment controls on the host.

If you switch from direct delivery to a pipeline using `elevenlabs agents push`, [reconcile the published version first](https://elevenlabs.io/docs/eleven-agents/customization/agents-as-code/gitops#handle-a-change-made-outside-git). A version published directly by Studio lacks the upstream CLI marker. The pipeline can skip that agent until you review and synchronize it with the official CLI.

## Use the CLI or local API

Set `STUDIO_PORT` to the port printed by the running service. Keep the output private.

```sh
export STUDIO_PORT=52140
.venv/bin/ags workspace delivery
.venv/bin/ags workspace delivery sandbox compare
.venv/bin/ags workspace delivery sandbox pull --kind assistants
.venv/bin/ags workspace delivery stage promote --source sandbox --pipeline desk
```

For the ElevenLabs example, start with `ags workspace delivery lab compare`. Use `ags workspace delivery lab pull --kind agents` to preview the selected provider branch. After enabling direct deployment, preview `ags workspace delivery lab deploy --kind agents`, `--kind tools` or `--kind tests`. Reconcile using the original target and commit.

Run only the command for your task. The other actions are `deploy`, `reconcile` and `handoff`. Review the JSON, then repeat the same command with `--apply PREVIEW_REVISION` using the returned `preview_revision`. A null revision means there is nothing to confirm. Confirmations expire after ten minutes, a new actionable preview for that target or a server restart. Each delivery request has a three-minute limit. Studio checks both deadlines before each provider write and CI push. If Git is still running, Studio waits for it to finish. Check the remote branch before retrying a timeout. If time runs out after some writes, reconcile the pending results before preparing the remaining changes.

Local clients can use `GET /api/delivery` and `POST /api/delivery/preview` with `{"target":"sandbox","action":"compare"}`. For a reviewed change, send the same body plus `preview_revision` to `POST /api/delivery/apply`. Use the same [local client safeguards](/agent-studio/reference/threat-model/) as the CLI.

## Verification limits

The offline tests use a simulated API and temporary Git remotes. With contributor dependencies installed, run `.venv/bin/python -m pytest -q tests/test_delivery.py tests/test_elevenlabs_delivery.py` and, after the web build, `npm test --prefix web -- tests/delivery.spec.ts`. The Vapi example from [GitOps revision 8f2dbb7](https://github.com/VapiAI/gitops/tree/8f2dbb7b5d74b9a1891eea3ed0c9fe8670f035eb/examples/starter) also completed a simulated deployment, two follow-up links and readback of twelve resources. With the [ElevenLabs CLI 1.21.0 example](https://github.com/elevenlabs/cli/tree/ccbc3ddf0b2face5d736d78b61de143a57a9c15a/cli/elevenlabs/workflow/fixtures/graph), the simulated API matched five primary resources and verified a separate update of the registered beta branch. Live account permissions, provider validation, protected branches and hosted CI need separate verification.
