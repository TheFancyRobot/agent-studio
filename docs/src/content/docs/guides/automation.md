---
title: Control a run from another agent
description: Use MCP, the CLI and REST to drive one shared conversation.
sidebar:
  order: 4
---

[Start the local service](/agent-studio/guides/quickstart/) first. All clients use the same server, selected with `STUDIO_PORT` (default 8765). In the browser, turn on **Follow** in Recent runs. Selecting a specific run or using Back or Forward turns off following. The shareable hash in a run link resolves only on a server with that history.

For an end-to-end exercise, [verify a local Pipecat agent across four clients](/agent-studio/guides/local-verification/).

Opening a run link takes precedence over the **Follow runs** start preference. Follow pauses when a new run arrives during editing, recording, grade review or an open dialog. Finish editing or discard the draft, close the dialog and choose **Resume Follow** to open the newest run. Use [Copy evidence link](/agent-studio/guides/quickstart/#navigate-recorded-evidence) to share a specific grade. A plain run ID opens the latest grade.

## Find an earlier run

Use `GET /api/runs?search=investigating` to search recorded run metadata. The server matches literal text without regard to case in the run ID, scenario ID or name, change reference, target, status, verdict and latest triage owner or disposition. Notes and transcripts are excluded. Use up to 200 characters. Results start with the newest match. Append `&offset=100` for the next 100 matches. An empty array means there are no matches left on that page.

The browser streams updates during a run and keeps polling for recovery. With a finished run open, Studio slows refreshes to every 12 seconds after three idle reads. Returning to the tab refreshes the view. Turn on **Follow** to keep watching for new runs from other clients.

## Run a suite from the terminal

For a policy check at launch and on retries, send `required_policy` (`block` or `warn`), `revision`, `integration_revision` and a suite name. CLI uses `--required_policy`, `--revision` and `--integration_revision`. Studio checks them before returning saved IDs. Refresh `integration_revision` from `project` after a server restart. The project also reports the default and suite-specific `gate_policy`.

The following commands use the [optional examples](/agent-studio/guides/quickstart/#try-the-examples). From the repository root, use the environment created by uv.

```sh
.venv/bin/agent-studio project
.venv/bin/agent-studio run booking --change fix-17 --target demo-fixed --wait
.venv/bin/agent-studio runs
```

Check the `encrypted` field in `project` before running sensitive tests. [Key management and migration](/agent-studio/guides/encryption/) require local operator access. Downloads and CLI output contain decrypted evidence.

Expect two completed runs with passing verdicts. Without `--wait` you get run IDs immediately. With it, the CLI prints every result and exits with the first applicable code below.

| Exit code | Meaning |
| --- | --- |
| 1 | At least one verdict is **fail**, even if another run is inconclusive or execution stopped early. |
| 2 | No failure was verified, but execution or grading was incomplete, or a verdict was inconclusive or unjudged. CLI and connection errors also return 2. |
| 0 | All runs completed and passed. |

Automation can pass `integration_revision` from `project` to `run` or `POST /api/runs` alongside the definition’s `revision`. Include `--integration_revision` for the CLI. A new request with stale settings is rejected before selecting a provider.

A rejected launch returns HTTP 422. Check `reason` alongside `detail`. The CLI and MCP include the same reason in the error message.

- `unknown_selection` means the scenario or suite is unavailable. Read `project` and choose a current ID.
- `queue_full` means this request started no runs. Wait for active jobs to finish, then retry the same request with the same `key` (CLI `--key`).

If the response was lost, check `GET /api/launches/{key}` before trying again. Reuse the original key and request to avoid duplicate calls.

To run against a saved Vapi, Retell, ElevenLabs or OpenAI Realtime target, find its account and display name in `project.targets`. Pass the exact target key as `--target` or `target`. A target passed to a suite launch applies to all members for that launch. See [account refresh commands](/agent-studio/guides/accounts/#automate-setup) to retrieve a changed catalog.

For CI, [use `--gate`](/agent-studio/guides/verification/) to return only counts and a decision under the project or suite policy.

## Read partial recognition

During a [Pipecat audio turn](/agent-studio/guides/connect/#watch-partial-recognition), run `.venv/bin/agent-studio show RUN_ID`, call MCP `show` or request `GET /api/runs/{id}`. For continuous updates, use the server-sent snapshots at `GET /api/runs/{id}/events`. A snapshot may contain this field.

```json
{
  "partial_recognition": { "attempt": 1, "turn": 2, "text": "Book Friday" }
}
```

Both numbers start at one and identify the current caller input. The interruption field `live.turn` refers to the **next** input. Replace the displayed text on each snapshot and clear it when the field is absent. Studio limits previews to 8,000 characters. A fast correction may skip a preview entirely.

If you combine streaming with polling or refresh after sending a turn, a delayed response can contain an older draft. Follow the web app’s approach and ignore the response if a stream update arrived while the request was in flight. A successful send still counts. Sending again could repeat a tool action.

Treat this text as untrusted and temporary. Avoid logging snapshots that contain sensitive speech. For evidence, read the numbered `recognition` events in the attempt. A missing final event leaves the words unverified.

## Automate an interruption

Save the [interruption scenario](/agent-studio/reference/definitions/#scripted-interruptions) in the project and run it in scripted mode. Use `show` to inspect the interrupting turn. Its `interruption` events distinguish the dispatch timing from the target’s confirmation. Rejudge saved evidence to change the checks. Start a new run to try another delay.

## Send a WAV file

Configure [Pipecat audio](/agent-studio/guides/connect/#pipecat), [Vapi voice](/agent-studio/guides/vapi/) or [Retell voice](/agent-studio/guides/retell/) first. For hosted agents, replace `pipecat-audio` below with the voice target key from `project.targets`. Use a fictional caller clip in mono, 16 kHz, signed 16-bit PCM WAV, up to 30 seconds. The CLI reads the file locally. If the CLI rejects the header or sample format, export a fresh PCM WAV from the original recording. Keep it outside the repository.

```sh
.venv/bin/agent-studio run confirm --target pipecat-audio --manual
.venv/bin/agent-studio show RUN_ID
.venv/bin/agent-studio audio_turn RUN_ID 1 ../caller.wav
.venv/bin/agent-studio show RUN_ID
.venv/bin/agent-studio end RUN_ID
```

Replace `RUN_ID` with the returned ID. Wait for `execution` to be `waiting` and use the current `audio_turn` number, starting at 1. Expect `{"accepted":true}` when Studio queues the clip. Wait for the reply and the next `waiting` state before ending. If a submission fails or times out, inspect `show` before retrying. Studio rejects a clip for a turn that has already advanced.

For MCP call `audio_turn` with `id`, integer `turn` and `pcm`. For REST send the latter two fields as JSON to the route below. Encode the raw little-endian PCM samples as standard base64 without line breaks or a WAV header. Both interfaces accept audio data directly and cannot open a caller-supplied file path. Treat the clip as sensitive when choosing an MCP client.

### Interrupt with a WAV file

During an interactive Pipecat audio, Vapi voice or Retell voice run, send a first turn and watch `show` or the event stream at `GET /api/runs/{id}/events` while the target responds. A snapshot may include the following temporary fields.

```json
{"live":{"turn":2,"window":"f18a7d60d61841f38a99bb2d7a3bd8d9"}}
```

Use both values from the same current snapshot. A null or absent window means you cannot interrupt right now. Studio rejects an explicit `null` in a send request. Omitting `window` selects the default `waiting` mode for ordinary turns. With [a prepared WAV](#send-a-wav-file), replace `RUN_ID`, `2` and `WINDOW` below.

```sh
.venv/bin/agent-studio audio_turn RUN_ID 2 ../correction.wav --window WINDOW
```

In REST or MCP, include `window` alongside `turn` and `pcm` using the format above. Only one clip can claim a speaking window. A successful response means the worker dispatched the audio. Vapi and Retell can confirm only the local send. On targets that report interruptions, look for `sent` and then `reported` on the new turn to confirm [acknowledgment](/agent-studio/guides/connect/#interrupt-a-speaking-agent).

If the window closes, the turn changes or a second client sends first, expect a rejection. Refresh the snapshot. To send normally, wait for `audio_turn` and omit `window` in a new request. After a timeout, check the transcript before retrying to avoid repeating a tool action.

## Record a two-way test

With [two-way Pipecat speech](/agent-studio/guides/connect/#review-call-audio), [Vapi voice](/agent-studio/guides/vapi/) or [Retell voice](/agent-studio/guides/retell/) configured, enable recording for one launch. For hosted agents, replace `pipecat-speech` below with the voice target key from `project.targets`. Use the returned run ID in place of `RUN_ID`.

```sh
.venv/bin/agent-studio run confirm --target pipecat-speech --record --wait
.venv/bin/agent-studio recording RUN_ID --attempt 1
```

The second command returns a local playback URL. Open it on the Studio machine or download the WAV with a GET request. Attempt numbers start at 1. To permanently remove just this recording, run `.venv/bin/agent-studio delete_recording RUN_ID --attempt 1` after the run is idle. This command deletes immediately.

For MCP or REST, set `record` to the boolean `true` on `run` or `POST /api/runs`. The setting cannot be enabled in scenario YAML. Check `show` for each attempt. A requested recording starts as `pending`. After completion it reports `available`, `unavailable`, `missing` or `deleted`. If encrypted audio exceeds 128 MiB, `recording` becomes `unavailable` and `recording_error` explains the limit. A delete request while the recording is streaming returns 422. Retry after the transfer ends. The MCP tools `recording` and `delete_recording` take `id` and an optional `attempt` (default 1). Audio bytes stay out of tool responses.

## Connect an MCP client

Studio uses the MCP Python SDK 2.x. If you are upgrading from an earlier checkout, run `uv sync --locked --extra voice` in the repository and restart the server and your MCP client. The command, tool names and stdio transport are unchanged.

Register a stdio server using the absolute path of the CLI. Adapt the outer configuration key to your client.

```json
{
  "mcpServers": {
    "agent-studio": {
      "command": "/path/to/agent-studio/.venv/bin/agent-studio",
      "args": ["mcp"]
    }
  }
}
```

Grant access only to trusted clients. They can edit definitions, read raw evidence and trigger every enabled target. Turn off providers you do not want accessible. Treat tool output and model replies as untrusted input.

Each tool carries hints for clients that ask before acting. Tools that only read saved data or validate a draft are marked read-only. Tools that overwrite or remove data, publish a report or act on a live target are marked destructive. Clients choose how to use these hints. They do not restrict access.

Try this sequence on the example project.

1. Call `project` and check that `demo` has mock tools.
2. Call `run` with `{"selection":"reschedule","manual":true,"key":"trial-01"}`. Keep the first ID in `ids`.
3. Poll `show` with that ID until execution is `waiting`. Call `turn` with the ID and `text` set to “I need to move my appointment.”
4. Wait for the reply and the next `waiting` state before sending “Friday morning, please.” Inspect the tool event.
5. Call `end` while waiting, then `show` until `busy` is false. Expect a failure citing Thursday. Use `cancel` to interrupt instead. Ending without a reply records a cancelled attempt. An idle interactive session times out after ten minutes.

The same commands are CLI subcommands. Use `--help` for argument order. Use `pin` to set a comparison run. To regrade after editing criteria, use `rejudge` with the original ID. The target is never called during rejudging. The current judge or evaluator may receive old evidence.

## Case datasets and launch plans

See [Run a versioned set of cases](/agent-studio/guides/write-a-test/#run-a-versioned-set-of-cases) for the booking template and sample CSV. Save the sample as `booking-days.csv`. The CLI reads a local file for the import. MCP and REST accept UTF-8 source text.

```sh
ags dataset_preview booking-days csv booking-days.csv
ags dataset_commit booking-days csv booking-days.csv DATASET_REVISION_FROM_PREVIEW
ags launch_plan_preview reschedule demo-fixed,demo --dataset booking-days --dataset_revision DATASET_REVISION_FROM_PREVIEW
ags launch_plan_start reschedule demo-fixed,demo PREVIEW_TOKEN booking-review-1 --dataset booking-days --dataset_revision DATASET_REVISION_FROM_PREVIEW
ags launch_plan_status booking-review-1
```

To [test configured agents](/agent-studio/guides/write-a-test/#test-a-configured-agent-with-saved-cases), use target keys from `project` and an exact dataset revision. Pass comma-separated keys in the CLI or MCP and an array in REST. Skip aliases and telephony targets. Check the rendered cases, agent identities, default speech services, tool policies and `external_attempts` in the preview. Only after approving the possible charges and actions, add `--confirm_external` to the start command. MCP and REST accept `confirm_external: true` at the top level of the start request. Omit it for a local demo. MCP labels the preview as read-only and the start as a potentially destructive action with external effects.

For later imports, supply the current revision with `--previous` in both steps. To recover an unconfirmed start, look up its key or repeat the identical start command. The preview token belongs to one Studio process. If Studio restarts and a plan has no saved receipt, preview again. Studio recovers recorded status after a restart without relaunching interrupted runs.

## REST reference

Use JSON bodies and `Content-Type: application/json`, including `{}` for actions with no parameters. See the [local OpenAPI schema](http://127.0.0.1:8765/openapi.json) when the server is running.

| Method and route | CLI or MCP name | Input |
| --- | --- | --- |
| GET /api/plugins | plugins | Inspect [installed backend manifests](/agent-studio/reference/plugins/) without activation |
| GET /api/project | project | Combined definitions, revision, targets, saved account labels and pins |
| GET /api/resources | resources | [Mapped checkout resources](/agent-studio/guides/workspaces/#choose-resource-paths), paths, IDs, destinations and the current service’s `edit_revision` |
| GET /api/workspaces | REST | Registered names, IDs, current checkout and running loopback ports. A checkout with in-place history returns only itself with an empty ID |
| GET /api/resources/source | REST | Supply an exact mapped `path` and `edit_revision` as query parameters. Returns local file text |
| POST /api/resources/preview | REST | Send `edit_revision`, `source` and `target`. Use the existing file path or an object with `provider`, `environment`, `kind`, `id` and `extension` from a supported destination. Review the diff and missing references |
| PUT /api/resources | REST | Send the reviewed request with its `preview_revision` to [save provider files](/agent-studio/guides/workspaces/#edit-provider-files) locally |
| POST /api/accounts | save_account | [Verify and import a profile](/agent-studio/guides/accounts/#automate-setup) from the client environment for CLI or MCP. REST supplies the credentials directly |
| POST /api/accounts/remove | remove_account | Provider, name and account revision |
| POST /api/project/preview | preview | [Preview changes](/agent-studio/guides/write-a-test/#preview-changes-before-saving) using the same fields as save, without writing |
| POST /api/project/examples | REST | Supply the current project `revision` to [add the examples](/agent-studio/guides/quickstart/#try-the-examples). Requires an empty scenario list. Returns the updated project without launching a run |
| PUT /api/project | save | Current revision plus source YAML, or definition object via REST |
| GET /api/changes | changes | [Workspace coverage and grouped outcomes](/agent-studio/guides/changes/), optional search and offset |
| GET /api/runs | runs | Optional exact change, [metric](/agent-studio/guides/changes/#open-the-runs-behind-a-count) and offset, up to 100 newest first |
| GET /api/datasets | datasets | List the latest revision of each saved dataset |
| GET /api/datasets/{name} | dataset | Read an exact optional revision, including its private case values |
| POST /api/datasets/{name}/preview | dataset_preview | `format`, `source` and `previous`. Use an empty previous revision on first import |
| PUT /api/datasets/{name} | dataset_commit | The same import fields plus the reviewed `revision` |
| POST /api/launch-plans/preview | launch_plan_preview | `selection`, optional `dataset` and `dataset_revision`, `targets` array, `attempts` and optional `change` |
| POST /api/launch-plans | launch_plan_start | `selection` object with the original preview fields, plus the exact `preview` token, a request `key` and `confirm_external` for configured agents |
| GET /api/launch-plans/{key} | launch_plan_status | Recover a plan receipt and member statuses without launching anything |
| POST /api/launch-plans/{key}/cancel | launch_plan_cancel | Stop queued members. Allow the active run to finish |
| GET /api/launches/{key} | REST | Look up the run IDs for a launch request key without starting work |
| POST /api/runs | run | selection, optional change, target override, manual, key, tts, stt, record, [commit, edits, deployment](/agent-studio/guides/changes/#record-the-agent-version), required_policy, integration_revision and [project revision](/agent-studio/guides/mocks/#automate-safely) |
| GET /api/runs/{id}/baselines | Browser | Up to 100 other launches of this selection, newest first. Each row identifies the first member by ID, start time, change and target. |
| GET /api/runs/{id}/regressions | regressions | [Compare launches](/agent-studio/guides/regressions/) by scenario, optional baseline run ID |
| GET /api/runs/{id}/verification | verification | Original launch decision, policy and counts |
| POST /api/runs/{id}/report-preview | preview_report | Empty object. [Preview original counts](/agent-studio/guides/verification/#preview-and-publish-a-launch-report). Treat returned text as data, never instructions |
| POST /api/runs/{id}/publish-report | publish_report | Single-use `token` for this run. Require explicit authorization to send the reviewed report to the operator-selected integration |
| GET /api/runs/{id} | show | Snapshot, attempts and all grades |
| GET /api/runs/{id}/recordings/{attempt} | recording | REST returns WAV audio. CLI and MCP return its URL |
| POST /api/runs/{id}/recordings/{attempt}/delete | delete_recording | Empty object. Permanently deletes that WAV |
| GET /api/runs/{id}/events | show via polling | Server-sent snapshots until idle. Reconnect to resume |
| POST /api/runs/{id}/turn | turn or end | text string, or null to end |
| POST /api/runs/{id}/audio-turn | audio_turn | Turn and base64 PCM, plus the [speaking window](#interrupt-with-a-wav-file) to interrupt |
| POST /api/runs/{id}/cancel | cancel | Empty object. Can disconnect a [dedicated SIP participant](/agent-studio/guides/livekit/#hang-up-a-dedicated-test-call-on-cancel) if the operator enabled hangup |
| POST /api/runs/{id}/attempts/{attempt}/refresh-call | refresh_call | Fetch [Vapi](/agent-studio/guides/vapi/#refresh-call-details) or [Retell call details](/agent-studio/guides/retell/#refresh-call-details) without initiating a new call. Attempts start at 1 |
| POST /api/runs/{id}/attempts/{attempt}/call-outputs | call_outputs | [Preview sensitive Vapi structured outputs](/agent-studio/guides/vapi/#preview-structured-outputs) without storing them. Attempts start at 1 |
| POST /api/inference-keys | save_inference_key | [Import a model role or speech profile key](/agent-studio/guides/inference-keys/) |
| POST /api/inference-keys/remove | remove_inference_key | Role, saved provider and revision |
| POST /api/runs/{id}/triage | triage | Append a [run note and disposition](/agent-studio/guides/changes/#triage-a-run) with an optional owner |
| POST /api/runs/{id}/manual-grade | manual_grade | Append a [manual judgment](/agent-studio/reference/verdicts/#review-a-manual-check) to the latest grade |
| POST /api/runs/{id}/calibration | calibrate | [Set or remove a judge reference](/agent-studio/guides/calibration/) with grade, attempt, check, expected and previous |
| POST /api/runs/{id}/failure-draft | failure_draft | [Draft a test](/agent-studio/guides/write-a-test/#create-a-test-from-a-failed-attempt) with one-based grade and attempt. Caller text is opt-in. |
| POST /api/runs/{id}/rejudge | rejudge | Pass the project’s `rejudge_revision` as `revision` to reject changed settings. An empty object accepts current providers. |
| GET /api/runs/{id}/launch-grades | launch_grades | Preview [suite rejudging](/agent-studio/guides/regressions/#rejudge-a-saved-suite) or inspect latest grades. Pass an optional `baseline` to [preview both launches](/agent-studio/guides/regressions/#rejudge-both-launches-together). |
| POST /api/runs/{id}/rejudge-launch | rejudge_launch | Supply the launch preview `revision` and the same optional `baseline`. Judge requests may incur charges. |
| POST /api/runs/{id}/pin | pin | Empty object, optional grade query parameter |
| GET /api/runs/{id}/compare | compare | Optional grade and baseline query parameters |

Grades are numbered from 1. The default is the latest. Compare uses the pinned grade unless you supply a baseline run ID, which selects that run’s latest grade. Inspect same_policy and same_definition before interpreting differences.

If grading is cancelled, `grading_error` explains the interruption in both `runs` and `show`. A previous verdict still belongs to its last completed grade. Check `busy` and `grading_error` before treating it as a fresh result. A successful rejudge clears the warning.

For **livekit-sip**, `sip_hangup_on_cancel: true` means the server is configured to attempt hangup. The cancellation response only acknowledges the request. Poll `show` until `busy` is false. Only `sip_disconnected: true` confirms the SIP participant left LiveKit. For [Twilio Elastic SIP](/agent-studio/guides/livekit/#twilio-elastic-sip-termination), only `twilio_end_confirmed: true` confirms that specific carrier leg ended. Check the carrier for unconfirmed calls, transfers and billing even if the run says **Cancelled**.

For Pipecat audio, Vapi voice or Retell voice, pass [speech profile names](/agent-studio/guides/speech-profiles/) as `tts` and, for two-way speech, `stt`.

For [Vapi](/agent-studio/guides/vapi/#check-the-call-version) and [Retell](/agent-studio/guides/retell/#check-the-agent-version) web calls, read `attempts[].deployment_check` in the run. For example, a call on version 2 with `deployment` set to `retell-v1` returns `{"observed":"retell-v2","matches":false}`. Omitted `matches` means no comparable label. A missing check means no recorded version.

Use a new key for each intended launch. Reusing a key with the original parameters returns the same IDs, even after restart. Different parameters return a validation error. After losing a turn response, inspect history before resending. Only launches support idempotency keys. The recorded actor identifies the client interface and is self-reported.

```sh
curl -fsS -H 'Content-Type: application/json' \
  -d '{"selection":"reschedule","key":"api-01"}' \
  http://127.0.0.1:8765/api/runs

curl -fsS http://127.0.0.1:8765/api/launches/api-01
```

Expect the same `ids` array from both requests. An empty lookup means no committed launch matches that request key yet. The original request may still be in flight. Use an opaque request ID, never a provider credential. The lookup does not recheck an approval policy. For an approved suite, repeat the original policy check before relying on its result.
