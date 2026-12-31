---
title: Run your first test
description: Start a workspace, create a test for your agent or try two offline examples without credentials.
sidebar:
  order: 0
---

Use a Git client with SHA-256 repository support, [uv](https://docs.astral.sh/uv/), Node.js 26 with npm and Python 3.14. This development preview runs on a single trusted workstation. Install from this repository. The package named `agent-studio` on PyPI belongs to a different project.

## Start a workspace

From the checkout, start Studio with one command.

```sh
uv run --locked ags serve
```

The first start needs internet access for the locked Python and browser dependencies. Studio builds the browser app from the trusted checkout when assets are missing or outdated. Enter a new passphrase of at least 12 characters and confirm it. Nothing appears as you type. Choose **y** to [remember the passphrase](/agent-studio/guides/encryption/#remember-a-passphrase) or press Enter to keep unlocking manually. [Back up your key](/agent-studio/guides/encryption/#back-up-and-recover) separately.

Keep the terminal open and visit [the local console](http://127.0.0.1:8765/). The server [omits individual HTTP requests](/agent-studio/reference/threat-model/#someone-can-read-the-terminal) from its log. Startup messages and errors still appear there. For Pipecat voice support, start with `uv run --locked --extra voice ags serve`.

New workspaces open on **Create your first scenario** with no scenarios or suites. Choose **Create scenario** to [write your first test](/agent-studio/guides/write-a-test/) or [try the examples](#try-the-examples). Opening an existing workspace keeps its scenarios, integrations and run history, including any examples from earlier versions.

### Choose a workspace

With no path, `ags serve` opens the current directory if it contains `studio.config.yml` or `studio.yaml`. Otherwise it opens the default workspace at `~/.local/share/agent-studio/workspace`. If `XDG_DATA_HOME` is an absolute directory, Studio uses that location in place of `~/.local/share`. The directories at the data home, Agent Studio, and workspace levels must belong to you. Only your account may write to the first two or access the workspace. The Agent Studio directory and workspace must be actual directories. The server prints the path it opened.

Choose the folder menu in the header, then **Add workspace** to [register a local repository or clone a remote](/agent-studio/guides/workspaces/#add-a-repository-in-the-browser). This also works from a non-Git workspace. Choose **Open** beside a stopped checkout to [set up encryption or unlock it](/agent-studio/guides/workspaces/#open-and-switch-workspaces). **Switch** takes you to a running workspace in the same tab.

New Git workspaces store private evidence outside the checkout. Existing workspaces keep their history in place. [Open multiple workspaces or reconnect a moved checkout](/agent-studio/guides/workspaces/#work-side-by-side).

For a new directory of your choice, run `uv run --locked ags init ../my-tests` once, then `uv run --locked ags serve ../my-tests`. On a headless machine, [configure a private key file](/agent-studio/guides/encryption/#use-a-private-key-file) before starting. Installed wheels with bundled browser assets do not need Node or npm at startup.

## Try the examples

In an empty workspace, select **Add example scenarios**. This saves **Reschedule an appointment**, **Confirm an existing booking** and the **booking** suite. Both scenarios use the local **demo** target. Adding them starts no tests and requires no provider keys.

If you customized an empty `studio.yaml`, adding examples keeps the project name, fixtures and rubrics but reformats the file and removes comments. Cancel the confirmation if you want to keep comments.

The guides use `../booking-lab` for the example files. If you already have scenarios and want to follow the walkthrough separately, stop Studio and run these commands from the checkout using a new directory.

```sh
uv run --locked ags init ../booking-lab --examples
uv run --locked ags serve ../booking-lab
```

The `--examples` flag adds the same tests during initialization. Skip `init` when reopening a workspace. If you already added the examples elsewhere, use that path in place of `../booking-lab` throughout the guides.

## Reproduce and fix the regression

1. Choose **Reschedule an appointment**. Leave **Target** set to **demo**. Run the test.
2. Execution completes. The verdict is **Fail**. Select **Book the requested day**. Event 4 shows a request for Thursday despite the caller asking for Friday.
3. Open **Triage, reports and baseline** and choose **Pin this run**. Select **Set up rerun**, choose **demo-fixed**, add a change reference such as `fix-17` and choose **Run test**.
4. Expect **Pass**. Compare with the pinned run. The caller turns and criteria stayed the same. Under **Baseline comparison**, choose **Show changed arguments**. Expect `day` to change from Thursday to Friday. Use **Baseline event #4** and **Current event #4** to check each recorded call. Only open private arguments where it’s safe to read them. Studio compares a cited call when that tool occurs once in the same turn on each side. For repeated calls, open the individual event links.

To try an unscripted conversation, choose **Interactive**. If the scenario has multiple attempts, **Edit attempts** takes you to the saved scenario setting. Changing it also affects scripted runs. Choose a single-attempt scenario to leave the original unchanged.

Choose **Start session**. Type a caller message and choose **Send**. Scroll up to read earlier turns and use **Jump to latest reply** to catch up. Choose **End and evaluate** to grade the turns you sent. Studio asks before discarding unsent text. If a session ends elsewhere while you are typing, copy the unsent message if needed, then choose **Discard unsent message** to clear it and allow Follow to resume. **Cancel run** stops the run after confirmation. Saved transcript events and recordings from completed attempts stay in history. Studio discards any pending recording and unsent microphone audio. A partial attempt may receive an inconclusive grade.

You can draft the next message as soon as the input returns. A late acknowledgment preserves newer text. If a send fails, check the transcript before resending. The demo only recognizes a few scheduling phrases. [Configure models and speech in Settings](/agent-studio/guides/settings/) or [connect a real agent](/agent-studio/guides/connect/) for natural conversation.

## Check a launch

For a suite with multiple scenarios, Studio opens the first run. While you stay on that page, the screen reader announcement tracks the whole suite. After every scenario finishes, it gives the original counts for passed, failed and incomplete runs. Open **Triage, reports and baseline** and choose **Check merge gate** to review those counts again.

If the project or integrations change while test setup is open, compare the previous and current destinations, speech profiles, evaluation services and tool policies. Check the provider settings and any version labels. **Use updated setup** accepts the current setup without running it. For a suite, review each member before accepting integration changes. If the project definition changed, reopen the suite.

If Studio shows **Launch unconfirmed**, the server may already have started the test. This also applies to suites.

- **Check status** reads the original request ID. When a match exists, Studio opens the first run. An empty result can mean the original request is still in flight.
- **Retry same request** resubmits the original inputs and request ID, even if you edited the form afterward. This can start the test if it never reached the server. A matching accepted request returns the existing runs.
- **Prepare new launch** stops tracking the request after confirmation. It does not cancel anything. A new launch can repeat charges or tool actions.

Only the request ID survives a reload in the same tab. After reloading, check status or look in **Recent runs**. If you closed the tab, check history before starting another test.

## Navigate recorded evidence

On small screens, open **Toggle navigation**. **Search workspace** filters scenarios, suites and the 100 most recent runs. The sidebar shows the 10 latest runs. Choose **All runs** for the rest. Check the match count or use **Clear search** to restore the lists. For older results, select **Search all runs**. It carries over your query. Change the text and press Enter to search again. For repeated tests, compare the time, target and change in **Recent runs**. Search results also show the short run ID. Hover or focus a row to inspect its details.

To skip long lists, press Tab from the search field, then Enter on **Skip results**. Selecting a scenario or run also moves focus to its heading. Tab reaches the actions. Shift+Tab, then Enter on **Back to search**, returns to your query. Escape or **Close** in the navigation drawer returns to the toggle.

Open a run and select a graded check with an evidence number. Press Enter to move keyboard focus to its first cited event. Studio highlights every citation for that check. Use **Back to check** on the first event to return to the judgment.

To share that judgment, choose **Copy evidence link** beside the run ID. The link includes the run, grade and attempt numbers and the event number when there is a citation. If the browser blocks copying, copy the selected address manually. The recipient needs access to the same workspace. A saved link still opens the chosen grade after a rejudge. Check **Latest grade** or **Historical grade** in Evaluation. If the evidence is unavailable, check the link before choosing **Open latest result**. That grade may differ.

Open **Triage, reports and baseline** in Evaluation. Studio remembers whether you leave it open. Choose **Add triage note** to start in **Owner (optional)**. Tab through the disposition and note. Collapsing the section keeps your draft and shows **Unsaved triage note**. Saving or cancelling returns focus to **Add triage note**. Press Escape in a report preview to return to **Preview report** when no publication is running.

If a workspace refresh fails, Studio shows a warning and retries the read automatically. The last visible results can be stale. The warning clears after a successful refresh. A separate action error stays visible until dismissed or you take another action. Automatic refresh never repeats the launch.

### Check review with a screen reader

Use the fictional [booking example](#reproduce-and-fix-the-regression). Run **Reschedule an appointment** on **demo**. Listen for the failed verdict and check that focus lands on the run heading. In **Evaluation**, find the **Book the requested day** button with **Evidence #4** in its name. Activate it. Verify that you can identify **Evidence event 4**, read Thursday in the tool arguments and use **Back to check** to return to the same button.

In the optional [team review](/agent-studio/reference/team-jobs/#review-a-shared-result), open a reviewed job with **Check status**. Expect **Job finished** and the current **Human review** decision. Read the original execution and verdict separately. Save a decision, then check the same job from the second account. Neither step should automatically read the entire revision ID and every result. Only the reviewer in this exercise should find **Review outcome** and **Save review**. Record the browser and screen reader versions and any missed or repeated announcements. Keep personal evidence out of reports.

## Keep your evidence

Commit `studio.config.yml` and the [mapped project files](/agent-studio/guides/workspaces/#edit-studio-definitions) or your existing `studio.yaml`. Run `ags workspace list` to locate the private directory for a Git workspace. Leave its `.agent-studio/` private. It holds transcripts, tool data and any [call recordings](/agent-studio/guides/connect/#review-call-audio) you opt to save. [Back up your key separately or migrate an existing plaintext workspace](/agent-studio/guides/encryption/). Stop the server before backing up this directory. Run one server per workspace. To reopen, repeat only the serve command. Use **Settings → Preferences** for the starting view or theme.

## Troubleshooting

- **Browser build failed**. Install Node 26 with npm and verify the checkout can reach your package registry. Read the build error and retry. If you started with the original `agent-studio serve` command from source, use `ags serve` to prepare the browser app.
- **Port in use**. Set `STUDIO_PORT=8766` in the environment of the server and every client. Visit the corresponding local port.
- **Unsafe default workspace location**. Inspect the directory named in the error. Check ownership, group and other permissions, and any symbolic links. Studio leaves an existing directory unchanged. A stricter `umask` affects newly created directories only.
- **Project already exists**. The initialization command refuses to overwrite a definition. Start the server with the existing directory.
- **Invalid project**. Correct the indicated file in your text editor. Run `ags workspace inspect PATH` to verify repository mappings. Check the [schema guide](/agent-studio/reference/definitions/) for required fields.

Next, [control a run with an agent](/agent-studio/guides/automation/) or [write your own checks](/agent-studio/guides/write-a-test/).
