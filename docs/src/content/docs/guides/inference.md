---
title: Choose inference providers
description: Use a local model for the target, caller or judge, then configure cloud endpoints independently.
sidebar:
  order: 4
---

Studio uses the inference services you provide. It never installs a model or falls back to a hosted service. These settings control text generation for the chat target, the simulated caller and the judge. For voice input and output use [speech profiles](/agent-studio/guides/speech-profiles/).

To choose from your provider's model list and save a connection without restarting Studio, use [Settings](/agent-studio/guides/settings/). Review the destination, then choose **Load models** to query its catalog or enter the model ID directly. A listing can include models the account cannot run or models that lack capabilities needed for a specific role. Verify access with a fictional test. For server-managed presets, [save a key for each role](/agent-studio/guides/inference-keys/). For a custom protocol, [install an inference plugin](/agent-studio/reference/plugins/#add-an-inference-provider) for one or more roles.

## Start with a local judge

Use an existing [Ollama server](https://docs.ollama.com/api/openai-compatibility) listening on `127.0.0.1:11434`. Run `ollama list` and choose an installed local model with JSON object support. The example uses `qwen2.5:7b`. Stop Studio before changing the server environment.

```sh
unset STUDIO_JUDGE_KEY
export STUDIO_JUDGE_URL=ollama
export STUDIO_JUDGE_MODEL=qwen2.5:7b
.venv/bin/agent-studio serve ../booking-lab
```

The shorthand uses the loopback API without authentication. A leftover key stops startup. Use the full compatible URL for another port or an authenticated proxy. Verify the model runs locally if sensitive data must stay on the machine. A loopback service can still forward requests elsewhere.

In a workspace with [example scenarios](/agent-studio/guides/quickstart/#try-the-examples), edit **Reschedule an appointment**. Add an **LLM judge** check named **Requested day**. Enter `The tool saves the day the caller requested.` Save and test against **demo** and **demo-fixed**. Compare the judgment with the exact argument check. Inspect cited events before trusting the result.

## Run a simulated conversation

Set `STUDIO_TARGET_URL` and `STUDIO_CALLER_URL` to `ollama` and set both corresponding `_MODEL` values to the same local model. Unset their `_KEY` variables. Keep the judge configured and restart Studio.

Add this scenario to the existing `scenarios` list in the YAML editor. Keep one copy of each scenario ID.

```yaml
- id: local-time
  name: Ask for a time
  target: chat
  turns:
    - I need to visit on Friday. Please ask me what time works.
  persona: You are scheduling an appointment. You still need to tell the receptionist your preferred time. Say 'Friday at 2 PM please.' Wait for confirmation before ending the call.
  max_turns: 2
  checks:
    - name: Time
      kind: judge
      turn: 1
      expect: The agent asks which time works.
```

Run **Ask for a time**. The first caller line is scripted. Look for a question from the agent, a generated caller reply, then a second agent answer. The check is scoped to the first exchange. With Ollama 0.24.0 and Qwen 2.5 7B, we observed both turns and a passing judgment citing the first agent answer.

If the caller model returns only `[END]`, Studio sends nothing more. If it returns `Friday at 2 PM please. [END]`, Studio sends the sentence, waits for the agent’s answer and finishes. The marker stays out of the spoken line and transcript. Give the caller an unfinished task if it stops after the first turn.

## Configure each role

For a server-managed connection, set `STUDIO_<ROLE>_URL`, `STUDIO_<ROLE>_MODEL` and, for hosted services, `STUDIO_<ROLE>_KEY`. Replace `<ROLE>` with `TARGET`, `CALLER` or `JUDGE`. Only the server reads these variables. Inject credentials using your secret manager. They are separate from [saved voice accounts](/agent-studio/guides/accounts/).

| URL setting | Model setting | Authentication |
| --- | --- | --- |
| `ollama` | Exact installed local tag | No key |
| Your HTTP or HTTPS API base, such as `http://10.0.0.42:8011/v1` | Model ID offered by your compatible endpoint | Optional bearer token |
| [OpenAI](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) `openai` | Chat Completions model ID | Project API key |
| [Anthropic](https://platform.claude.com/docs/en/api/messages/create) `anthropic` | Claude Messages model ID | Workspace-scoped Developer API key |
| [Synthetic](https://dev.synthetic.new/docs/openai/chat-completions) `synthetic` | Full ID including `hf:` | Synthetic API key |
| [Google Gemini](https://ai.google.dev/gemini-api/docs/openai) `gemini` | Gemini model ID | Gemini API key |
| [Azure OpenAI](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/latest) `azure:my-resource` | Deployment name | Resource API key in the `api-key` header |
| [Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-chat-completions.html) `bedrock:us-west-2` | Supported model ID in your region | Bedrock API key as a bearer token |

Replace the Azure resource or AWS region with your own. The Bedrock preset uses the standard regional runtime endpoint and requires a Bedrock API key. IAM request signing is unavailable. The Anthropic preset uses Messages. The others use Chat Completions. A full URL must be a base without the final `/chat/completions`, embedded credentials, query parameters or fragments.

The hosted configurations were tested against HTTP fixtures. A test may incur charges and send [conversation evidence](/agent-studio/guides/connect/#local-inference) off the machine.

## Use a hosted judge with a local target

Leave your local target and caller settings unchanged. Stop Studio and select a judge preset on the Studio server. For example, replace the model ID below with a Claude model your workspace can access.

```sh
unset STUDIO_JUDGE_KEY
export STUDIO_JUDGE_URL=anthropic
export STUDIO_JUDGE_MODEL=your-model-id
export STUDIO_JUDGE_KEY_SOURCE=workspace
.venv/bin/agent-studio serve ../booking-lab
```

[Save the judge key](/agent-studio/guides/inference-keys/) in the encrypted workspace. For OpenAI, use `openai` and the matching model and key. Remove a previously saved key for a different provider before switching. Run one fictional scenario with a judge check. Inspect the judge identity and cited events. The check can send messages and tool results to the judge even if the conversation ran locally.

- **Anthropic** uses [Messages version 2026-10-21](https://platform.claude.com/docs/en/api/migration-2026-10-21) with a 512-token output limit. Choose a model supporting [structured output](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) for judging. Studio needs a key scoped to a workspace. Organization keys requiring a separate workspace header are unsupported.
- **OpenAI** uses Chat Completions with `max_completion_tokens` set to 512. Choose a model supporting JSON object mode for judging. Reasoning can use up the completion budget. For spoken sessions use [Realtime](/agent-studio/guides/realtime/) separately.
- Both presets leave sampling at provider defaults. For other built-in chat endpoints, check support for temperature zero and `max_tokens` set to 512. If a reply is refused or truncated, check the model settings before retrying.

## Recover from a model outage

Check the role in the run error or judge result. Studio sends a request to the configured model for that role. It does not switch to another provider or retry a failed HTTP request. A later check or another attempt can still issue its own request.

| Affected role | What you can trust | What to do next |
| --- | --- | --- |
| Target | A submitted caller line does not prove the agent answered. | Check execution and the last recorded event. Confirm any tool effects before starting another run. |
| Simulated caller | Earlier replies can still satisfy checks even when the next caller turn failed. | Inspect the last complete exchange and the separate execution error. Start a new run to continue testing. |
| Judge | The affected criterion is inconclusive. A separate failed criterion still takes precedence. | Fix access and [rejudge saved evidence](/agent-studio/guides/regressions/). This can incur judge charges but does not call the target again. |

For a connection failure, check the endpoint from the machine running Studio. For a timeout, check whether the service processed the request before retrying. HTTP 401 or 403 calls for checking credentials and model access. For 429 check usage limits. For a 5xx response check service health. For an invalid or incomplete reply, check that the named role uses a compatible model and response format. Check the provider for a refusal or output limit before retrying. Studio omits the provider response body from these diagnostics. Keep secrets out of the test and any support report.

## Troubleshoot a missing result

- **Startup stops.** Check the model name, endpoint and key for each configured role. Remove unused role variables and restart.
- **No target or caller reply.** Check service logs for access errors, unsupported parameters and timeouts. Studio rejects empty replies and completions reported as truncated or content-filtered. Check execution separately from the verdict.
- **Judge is inconclusive.** Check that the model returns a complete JSON object with valid event IDs. After correcting its settings, restart Studio and rejudge saved evidence. Rejudging can send the same events to the newly configured judge.
