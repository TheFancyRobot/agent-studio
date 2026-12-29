---
title: Write a test
description: Define what the caller says, which agent to test and how to check the response.
sidebar:
  order: 1
---

1. In an empty workspace, choose **Create scenario**. To add another, use **New scenario** beside **Scenarios**.
2. Enter a **Name** and a unique **Scenario ID** such as `greeting`. Choose a **Default target**. If you need to [configure an integration](/agent-studio/guides/settings/), do that before opening the editor.
3. Under **Caller turns**, enter the first message. For example, ask a test agent to say “hello”. Add an **Agent says** check for `hello` to verify the reply.
4. Choose **Preview** and review the proposed changes. Save the scenario. Review the target and any external tools in **Test setup** before choosing **Run test**.

If a field needs attention, Studio focuses **Correct these fields** above the form. Press Tab to reach a correction and Enter to open the affected field. If your screen reader moves to a newly expanded section, Tab goes into that section. Corrections clear as you edit.

For a server validation error, expand **Validation details** in the form. After choosing **Project YAML**, press Tab to edit **Project source**. If the file is invalid, open **YAML diagnostics** for the parser details.

If Orca treats letters as navigation commands, return to the text field and listen for **Focus mode**. Use [Orca modifier + A](https://help.gnome.org/orca/commands_reading.html) to switch from browse mode. Check the draft before saving.

The [optional examples](/agent-studio/guides/quickstart/#try-the-examples) below use a fictional booking to show how to test an action separately from the spoken reply.

## Define the interaction

The caller asks to move a booking. The agent asks for a new date. The caller says “Friday morning, please.” The scheduling tool should receive Friday. The agent should then confirm the date returned by the tool.

## Decide what counts as success

| Check | Evidence | Rule |
| --- | --- | --- |
| Ask for a date | Transcript | The agent asks which day works. |
| Use the requested day | Tool request | The day argument is Friday. |
| Confirm the saved date | Tool response and agent reply | The reply matches the saved date. |

Keep the last two checks separate. A booking saved on Thursday and confirmed as Thursday satisfies the confirmation check but fails the requested-day check.

## Reuse caller turns and checks

A **fixture** shares scripted caller turns. A **rubric** shares a set of checks. Use them independently or together. For example, compare two targets with the same question and grading criteria.

1. In the sample project, open **Confirm an existing booking** and choose **Edit**, then open **Advanced**. Under **Caller fixture**, choose **Create a shared fixture** and enter `status`. Under **Evaluation rubric**, choose **Create a shared rubric** and enter `date`. Preview and save.
2. Choose **New scenario**. Give it a new name and ID. Select **demo-fixed**, then choose `status` and `date`. Review the linked text and checks. Preview the file to see the names in place of lists. Save and run the new scenario.
3. To make a one-off exception, reopen the saved scenario and choose **Only this scenario**. Edit the local copy and preview before saving. While choosing between alternatives in an unsaved form, returning to this option restores the original local fields.

To update every linked scenario, edit the shared lists in **Project YAML**. Check all uses of the ID before saving. The next run uses the updated lists. **Rejudge** applies the current rubric to the existing evidence. It never replays changed caller turns. Earlier grades and original launch gates stay intact.

Keep shared content fictional. It lives in the same unencrypted file as other tests. See the [project file example](/agent-studio/reference/definitions/#shared-fixtures-and-rubrics) for automation.

## Remove a caller turn

When a removal affects checks or an interruption, review the changes before choosing **Apply removal**. This changes the form draft only. Cancel or press Escape to keep the original line.

- For each local check on the removed line, choose another turn, **Any turn** or **Delete check**. Later scripted turns take their local checks with them. Checks beyond the original script keep their numbers for simulated or interactive calls.
- A shared rubric keeps its turn numbers. Review which line each affected check would now evaluate and explicitly accept that change. To adjust the checks for just this test, cancel and select **Only this scenario** under **Advanced → Evaluation rubric** first.
- If the interrupting line disappears or becomes the first turn, choose a new interrupting turn or remove the interruption. A reassigned interruption keeps its delay.

## Preview changes before saving

**Form** edits one scenario. **Project YAML** edits the combined definition. Each keeps its own draft while the editor is open. Cancel or press Escape, then choose **Keep editing** to return to both drafts. **Discard changes** closes the editor and clears both.

1. In **Edit**, change the first caller turn to `Can I book Friday?` and choose **Preview**. Studio validates the draft against the revision you opened. This leaves the file untouched and makes no agent or model calls.
2. Read **Change summary** for affected scenarios, turns, checks, targets and shared definitions. For a [split project](/agent-studio/guides/workspaces/#edit-studio-definitions), check the affected paths and expand **Line changes by file**. For a single file, expand **Line changes in studio.yaml**. A minus sign marks removed lines and a plus sign marks added lines. Expand **Proposed source** to see the proposed project. Split projects rewrite only the changed files. For a single file the form normalizes the whole project, so unchanged scenarios can move and comments disappear. Select **Back to edit** or press Escape to keep working. To preserve comments, edit the individual files on disk or use **Project YAML** for single-file projects.
3. Choose **Save changes** to write only the reviewed draft. If saving would discard edits in the other tab or the form may remove comments, Studio opens the preview first. Review the warning before confirming. The **Save changes** button includes these warnings in its screen reader description. If someone else saved first, go back, copy your edits, reopen the latest project and reapply them. Studio checks the revision again when saving. Avoid writing the same file from an external editor during a save. External programs do not share Studio’s revision check.

A matching draft shows **No changes**. In single-file mode, if the two versions together contain more than 4,000 newline characters, expand **Proposed source** to review the whole file. The line comparison is unavailable for projects this large. Previews may include private prompts or mock data. Keep them in your workspace.

For automation, call `preview` from MCP or run `agent-studio preview REVISION "$(cat proposed.yaml)"` with a non-sensitive example. Shell substitution removes trailing newlines. For exact file contents, send the project revision and the proposed YAML in `source` to `POST /api/project/preview`. When the project definition changes, the response includes a `summary` list. A valid replacement for a malformed file still gets a diff, but the summary is unavailable. Every preview contains the validated `source` and a `diff` string, empty for identical drafts or null for the large-file view. To save after review, send that source and the original revision to `PUT /api/project`.

## Reproduce a failure

Make the test target submit Thursday. Save the request, result and final reply as separate evidence. Verify that the requested-day check fails. Correct the target, repeat with the same caller and compare the two attempts.

If you can only hear the call, [choose a mode](/agent-studio/guides/choose-a-mode/) that exposes tool events or expect an [inconclusive check](/agent-studio/reference/verdicts/).

## Walk through a local booking check

With the booking examples installed, open **Datasets and test plans → Launch plan** and expand **Booking walkthrough**. Choose **Prepare booking comparison** to select the rescheduling example with \`demo-fixed\` and \`demo\`. Preview the current caller turns, checks, mock targets and attempt count before starting. Studio makes two local mock attempts only after you select **Start**. An edited example can produce different results.

When both runs finish, open **Open demo evidence**. The original demo books Thursday instead of Friday. Open **Triage, reports and baseline** and choose **Compare launches** to inspect the two original outcomes. The comparison can be exported or used alongside any release review process. If you leave before finishing, open **Resume booking walkthrough** in the same browser tab to find the saved receipt.

## Run a versioned set of cases

Use a case dataset to compare one scenario template against the two built-in booking agents. The example below uses fictional data and mock tools.

1. Edit **Reschedule an appointment**. Replace the second caller turn with `{{input.day}} morning, please.` and the **Book the requested day** check’s expected value with `{{expect.day}}`. Change the final reply check’s expected value to `{{expect.day}}` as well. Preview and save this template.
2. Open **Datasets and test plans**. Name a dataset `booking-days` and paste or select a CSV file.

   ```csv
   id,input.day,expect.day,tags
   friday,Friday,Friday,booking
   thursday,Thursday,Thursday,booking
   ```

3. Choose **Preview import**. Inspect the case IDs and the added, changed and removed counts. Correct any reported rows, then choose **Save revision**. To replace or extend the dataset, import the full next snapshot under the same name. Removed cases stay available in older revisions. The latest revision must still match the version you previewed.
4. In **Launch plan**, choose the dataset, a specific revision and the scenario template. Select `demo-fixed` and `demo`. Preview with one attempt per case per target. Expect four planned attempts. Expand **Inspect resolved cases** to check the literal substitutions, then choose **Start 4 attempts**.
5. Open a run from the receipt. The Friday case should pass on `demo-fixed` and fail on `demo`. **Compare launches** links corresponding cases by stable ID. Changes to resolved inputs or checks may make a case’s earlier results incomparable.

Use up to 100 rows and 500,000 characters per import. In JSONL, write one object per line with an `id`, optional string maps `inputs` and `expected`, and optional string array `tags`. CSV uses `input.` and `expect.` column prefixes and space-separated tags. IDs use letters, digits, periods, underscores and hyphens. Input placeholders expand in caller turns. Expected placeholders expand in text, tool-argument and tool-result checks. The definition selects the tools and target behavior. Missing placeholder values stop the preview.

Datasets use the history database and follow that workspace’s storage mode. The resolved case and its revision are saved with the run. A dataset edit preserves prior runs. **Rejudge** uses the saved case scenario. **Plan another test** starts a new preview with the recorded dataset revision and the current version of its template, if it still exists. Comparison exports include case IDs and revision references. They omit case input and expected values.

Plans allow up to 100 total attempts across all targets. Use scripted caller turns without interruptions, acoustic settings, saved decision context, simulated callers or external grading. **Cancel queued runs** leaves the active run and completed evidence available. If a start response is lost, use **Retry same request** or **Find receipt** with the same request key. The [automation reference](/agent-studio/guides/automation/#case-datasets-and-launch-plans) covers CLI, REST and MCP.

## Test a configured agent with saved cases

Start with a dedicated test agent that has no external actions, transfers or webhooks. Check the provider’s cost and duration limits. A web call can cost money. Use fictional inputs and check where your voice and transcription services send data.

1. Save the two-row `booking-days` dataset above. Make a separate scenario with one caller turn, `Please check {{input.day}} for me.` Add an **Agent says** check for `{{expect.day}}`. Use a test agent that answers with the requested day.
2. In **Launch plan**, choose the saved dataset, revision and new template. Clear both demos and select one configured voice or chat target. Without a dataset, only the demos are available. An active SIP call requires a separate single test.
3. Choose **Preview launch plan**. With one attempt per case, expect two attempts. Verify the account and agent, mode, tool policy, version and any default speech profiles. Expand **Inspect resolved cases** to see the exact caller turns and checks. Preview sends nothing to the agent.
4. Confirm that you approve sending the cases, any charges and possible tool actions. Choose **Start 2 attempts**. Each attempt starts a fresh session. Plans run sequentially and keep a separate launch per target. They save transcripts without recording audio in Studio. Provider retention settings still apply.
5. Inspect both replies and the checks they satisfied. A day match can pass even when a reply repeats. Set a **Reply within (ms)** limit appropriate for the task to catch long replies and use manual review to check wording. Compare the original results in [release trends](/agent-studio/guides/changes/#compare-release-trends).

A failed check leaves the remaining cases scheduled. An execution error, failed cleanup or cancellation of an active run stops the rest of a plan that includes configured agents. Open the affected run and verify any uncertain session in the provider dashboard before starting another plan. If a preview goes stale, review the new settings and preview again.

For team use, a worker operator can approve [one private case dataset](/agent-studio/reference/team-jobs/#run-a-private-case-dataset) for a queued template. For [configured agents](/agent-studio/reference/team-jobs/#approve-cases-for-a-configured-agent), the operator reviews the resolved cases and confirms the attempt count in a private terminal. The agent receives the test requests. Team summaries identify the target and report results by row number.

## Curate a saved failure into a case

After a run completes, open a graded attempt with a failed check. Choose **Create test from failure**, then **Stage dataset case**. You can stage up to 20 attempts from different runs in one browser tab. Return via **Datasets and test plans → Curate failures**. Staging and saving issue no target calls.

Enter fictional values for the input and expected fields used by your scenario template. For example, a template with `{{input.day}}` and `{{expect.day}}` uses the field name `day` for both values. Select the saved failed checks that explain why the case matters. These checks remain evidence references. The template defines how the new case is graded.

Enter a dataset name and choose **Preview curated cases**. Remove duplicate intent and expected values, fix any case IDs already in use, and review the exact additions before saving. Saving appends the reviewed cases to a new immutable revision. If another editor has changed the destination since preview, review the new contents before retrying.

The dataset contains the fictional values you entered and an editable case ID generated independently of the source run. Source run IDs, grades, attempts, and check names are kept in local history. Open the saved revision’s **Private source evidence** to return to a cited attempt. The source lists the exact checks selected during curation. Saving a newer revision refreshes the revision list and keeps an explicitly selected historical revision open. Studio does not copy transcripts, audio, provider details, or tool payloads into the curated dataset.

### Cite an imported trace event

You can turn an observation from another workspace or a shared team job into a case. Start with a [redacted trace file](/agent-studio/guides/verification/#exchange-a-redacted-trace-file). The file shows event order and types. It cannot prove that an agent failed or tell you what it said. Verify the observation separately.

1. In workspace navigation, choose **Import trace file**, select the JSON file, then choose **Preview trace**. From **Trace preview ready**, press Tab to reach **Inspect events**. Review the events and choose **Import trace** if the file is new to the workspace.
2. Choose an **Event to cite privately**, then **Stage dataset case**. For example, cite the tool event for a booking change. Staging the same event again opens the existing staged case.
3. Enter fictional values for your template. For a day change, you might use `day` for both fields and `Friday` for both values. Check the destination and choose **Preview curated cases**. Only the case ID and the values you entered go into this case. The trace supplies no grade or failed checks.
4. Choose **Save curated revision**. Open **Datasets**, select the saved revision and expand **Private source evidence**. Check the trace ID, event number, turn, type and any parent event. The source stays with unchanged cases. Editing or removing a case leaves its original citation on the earlier revision.

The preview and save results receive keyboard focus unless you move to another control while waiting. If a second preview fails, review the message and preview again before importing or saving. Your staged values stay in the tab.

Reopen **Datasets and test plans → Curate failures** to finish staging in the same tab. The 20-case limit includes both imported events and local attempts. Studio accepts its version 1 trace format. Keep raw provider logs, recordings, credentials and identifying values out of the file and dataset. Import, staging and saving make no target calls.

## Reuse a simulated caller profile

Open **Advanced** in the scenario editor and choose **Caller profile** to reuse caller behavior across tests. Create a shared profile with a goal, a turn limit and one behavior: **Brevity**, **Correction**, or **Handoff**. The profile applies when the simulated caller continues after the scripted turns. The scenario still owns its expected replies and tool checks. A configured caller model is required for scripted execution with a profile.

The launch shows the resolved caller instructions and profile revision. Edit a shared profile in **Project YAML** under `caller_profiles` and preview the project change. The next run uses the updated revision. Existing runs keep their original resolved instructions, turn limit and profile revision.

### Check a caller profile over audio

Start the [local PCM echo server](/agent-studio/guides/websocket/#start-a-local-echo-server) and follow its caller-first setup. Leave its terminal open to count **Turn received** lines. Configure a [caller model](/agent-studio/guides/inference/) and both [speech roles](/agent-studio/guides/speech-profiles/). Use fictional speech. A hosted target can incur charges or run tools.

1. Give two scenarios the same profile. Choose **Brevity**, set a two-turn limit and ask the caller to say “Can you hear me clearly?” after the greeting comes back.
2. Give each scenario one scripted greeting, “Hello, this is a test.” Check for `test` in reply one and `hear me` in reply two. Run the first scenario on **websocket**. Expect a scripted greeting, a recognized echo, a model-generated question and a second recognized echo.
3. Change the profile to **Correction**. Preview both affected scenarios, save and run the second scenario. Check the new profile revision and inspect what the model actually said. Wording can vary.
4. Count the **Turn received** lines before rejudging. Expect four for two complete two-turn runs. Keep the echo server running. Restart Studio and rejudge both runs. Check that the line count stays the same and that both saved revisions, audio timing and original grades remain intact. If recognition or generation differed, inspect the matching caller and reply events before changing the checks.

One local run of this exercise used Ollama `qwen2.5:7b`, the macOS Samantha voice and on-device Apple recognition in English. Both checks passed in each run. For an authorized hosted exercise, see [Check a generated ticket number](/agent-studio/guides/vapi-pizza/#check-a-generated-ticket-number).

For a [Retell voice test](/agent-studio/guides/retell/), ask a fictional schedule agent to respond to an availability question with “Which day should I check?” Give two scenarios that same opening request. Use a two-turn **Brevity** profile to ask for Thursday in the first test. Change the shared goal to Friday, preview both affected scenarios and run the second. Verify the generated day at event 3 and the answer at event 4. Set a time limit on the second reply if a long answer would be a failure.

Both live calls used a tool-free test agent with reminders off, the same local caller model and on-device speech. Each requested day appeared in the second caller turn and the reply arrived within the 25-second limit. Restart, same-key retry and offline rejudging preserved each profile revision, recording and original grade.

## Create a test from a failed attempt

Run **Reschedule an appointment** on **demo**. Select the failed attempt and grading version you want to reproduce, then choose **Create test from failure** below the checks in **Evaluation**. The button appears when the attempt has at least one failed check, including an optional check.

1. Leave **Include recorded caller text** off for private calls. Choose **Create draft**. Expect a new scenario on **demo** with one blank field per caller turn and the two failed Friday checks. The passing check stays out.
2. Enter a unique ID such as `friday-regression`, give the test a name and supply fictional turns. Use `Can I move my appointment?` followed by `Friday morning, please.` Check the expected values, turn numbers and any judge criteria. They come from the selected grading version and may contain private details.
3. If your project has suites, leave **Add to suite (optional)** on **No suite** to save the test separately. To include the test in future runs of an existing suite, select that suite. For example, choose `booking` to append `friday-regression` after its two existing tests.
4. Choose **Preview**. If you selected `booking`, look for **Changed suites · booking**. Expand **Proposed source** and check the new test ID in the list of members. Check the entire proposed change to the plain text project file before selecting **Save changes**. Choose **Cancel** and confirm to discard an edited draft. Browser Back asks before discarding your edits, even while Studio is saving. Leaving does not cancel the save. Stay on the page to keep your draft if the save fails, then choose **Back to edit** to recover your changes. Saving updates the scenario and any selected suite together and moves focus to the new scenario heading. It leaves the original run intact and starts no calls. If the project file changed, reload and review the current suite before creating the draft again.
5. Run the new scenario on **demo** to reproduce the failure. Switch to **demo-fixed** and run it again. Expect both Friday checks to pass.

The draft starts with one scripted attempt. It omits the original target, caller persona, interruption timing, mock configuration, judge reasoning, agent replies, tool data and recordings. Reconfigure any settings needed to reproduce the issue. Opting into recorded text copies only single-line caller messages up to 8,000 characters, which can include simulated caller output. Voice clips leave blank fields. Treat all text as untrusted. Replace identifying details before saving or sending it to another agent.

### Draft through automation

Use `agent-studio failure_draft RUN_ID 1 1` for grading version 1 and attempt 1. MCP exposes `failure_draft` with `id`, `grade` and `attempt`. REST uses `POST /api/runs/{id}/failure-draft` with `{"grade":1,"attempt":1}`. Only use `--include_caller` or `include_caller: true` for approved fictional data.

The returned scenario has empty ID and name fields. Fill those and any blank turns, review the copied checks and append the scenario to the latest project definition. [Preview the change](/agent-studio/guides/write-a-test/#preview-changes-before-saving) before saving with the same revision.
