import { expect, test, type Page } from "@playwright/test";
import { openSections } from "./sections";
import type { Project } from "../src/types";
const button = (p: Page, name: string) =>
  p.getByRole("button", { name, exact: true });
test("two editor drafts survive a cancelled exit and only reviewed YAML is saved", async ({
  page,
}) => {
  const p: Project = await (await page.request.get("/api/project")).json();
  let written;
  await page.route("**/api/project", async (r) => {
    if (r.request().method() !== "PUT") return r.continue();
    written = r.request().postDataJSON();
    await r.fulfill({ json: p });
  });
  await page.goto("/");
  const b = (name: string) => button(page, name);
  await b("Edit").click();
  const field = page.getByLabel("Name", { exact: true });
  await field.fill("Only in form");
  await b("Project YAML").click();
  const yaml = page.getByLabel("Project source");
  const revised = "# preserve\n" + p.source;
  await yaml.fill(revised);
  await page.keyboard.press("Escape");
  await b("Keep editing").click();
  await expect(yaml).toHaveValue(revised);
  await b("Form").click();
  await expect(field).toHaveValue("Only in form");
  await b("Save changes").click();
  const preview = page.getByRole("dialog", { name: "Preview changes" });
  await expect(preview).toContainText(/discard.*Project YAML/i);
  await expect(b("Save changes")).toHaveAccessibleDescription(
    /discard.*Project YAML draft.*reformats studio.yaml/,
  );
  await expect(
    preview.getByRole("heading", { name: "Change summary" }),
  ).toBeVisible();
  expect(written).toBeUndefined();
  await b("Back to edit").click();
  await b("Project YAML").click();
  await b("Save changes").click();
  await expect(preview).toContainText(/discard.*Form/i);
  await expect(b("Save changes")).toHaveAccessibleDescription(
    "Saving Project YAML will discard your unsaved Form draft. Go back to keep editing both.",
  );
  await preview.getByText("Proposed source", { exact: true }).click();
  await expect(
    preview.getByLabel("Proposed source", { exact: true }),
  ).toHaveText(revised, { useInnerText: false });
  await b("Save changes").click();
  await expect(preview).toHaveCount(0);
  expect(written).toEqual({ revision: p.revision, source: revised });
});
test("large preview keeps raw project text behind the source disclosure", async ({
  page,
}) => {
  const draft =
    "# line\n".repeat(4001) + "version: 1\nproject: Demo\nscenarios: []\n";
  await page.route("**/api/project/preview", (r) =>
    r.fulfill({ json: { source: draft, diff: null } }),
  );
  await page.goto("/");
  await button(page, "Edit").click();
  await button(page, "Preview").click();
  const preview = page.getByRole("dialog", { name: "Preview changes" });
  await expect(preview.getByText(/This project is large/)).toBeVisible();
  const proposed = preview.getByLabel("Proposed source", { exact: true });
  await expect(proposed).toBeHidden();
  await preview.getByText("Proposed source", { exact: true }).press("Enter");
  await expect(proposed).toBeVisible();
  await expect(proposed).toHaveText(draft, { useInnerText: false });
});
test("empty form has one linked correction per field on a phone", async ({
  page,
}) => {
  await page.goto("/");
  await button(page, "New scenario").click();
  await page.setViewportSize({ width: 375, height: 740 });
  await button(page, "Save changes").click();
  const summary = page.getByRole("group", { name: "Correct these fields" });
  await expect(summary.getByRole("heading")).toBeFocused();
  await expect(summary.getByRole("button")).toHaveCount(3);
  for (const [name, value] of [
    ["Name", "A scenario"],
    ["Scenario ID", "my-test"],
    ["Turn 1", "Hello"],
  ]) {
    const field = page.getByLabel(name, { exact: true });
    await expect(field).toHaveAttribute("aria-invalid", "true");
    await summary.getByRole("button", { name: new RegExp(name) }).click();
    await expect(field).toBeFocused();
    await expect(field).toBeInViewport({ ratio: 1 });
    await field.fill(value);
    await expect(field).not.toHaveAttribute("aria-invalid", "true");
  }
  await expect(summary).toHaveCount(0);
  await button(page, "Cancel").click();
  await button(page, "Discard changes").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
test("incompatible attempts block only interactive launch and link to Attempts", async ({
  page,
}) => {
  const p: Project = await (await page.request.get("/api/project")).json();
  p.definition.scenarios[0].repeats = 2;
  await page.route("**/api/project", (r) => {
    if (r.request().method() === "PUT")
      p.definition = r.request().postDataJSON().definition;
    return r.fulfill({ json: p });
  });
  await page.goto("/");
  const target = page.getByRole("combobox", { name: "Target", exact: true });
  await target.selectOption("demo-fixed");
  await button(page, "Interactive").click();
  await expect(button(page, "Start session")).toBeDisabled();
  await button(page, "Edit attempts").click();
  await expect(page.getByLabel("Attempts", { exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await button(page, "Scripted").click();
  await expect(button(page, "Run test")).toBeEnabled();
  await button(page, "Interactive").click();
  await button(page, "Edit attempts").click();
  await page.getByLabel("Attempts", { exact: true }).fill("1");
  await button(page, "Save changes").click();
  await expect(button(page, "Start session")).toBeEnabled();
  await expect(target).toHaveValue("demo-fixed");
});
test("slow launch announces acceptance and the final verdict with reduced motion", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const announcements: string[] = [];
  await page.exposeFunction("announce", (text: string) =>
    announcements.push(text),
  );
  const release = Promise.withResolvers<void>();
  await page.route("**/api/runs", async (r) => {
    if (r.request().method() === "POST") await release.promise;
    await r.continue();
  });
  await page.goto("/");
  const status = page.getByRole("status", { name: "Run status" });
  await status.evaluate((el) => {
    new MutationObserver(() =>
      Reflect.get(window, "announce")(el.textContent),
    ).observe(el, { subtree: true, childList: true, characterData: true });
  });
  try {
    await button(page, "Run test").click();
    await expect(button(page, "Starting…")).toBeDisabled();
    await expect(status).toContainText("Starting");
  } finally {
    release.resolve();
  }
  await expect(status).toContainText(/Fail/i);
  await expect
    .poll(() => announcements)
    .toEqual(["Starting…", "Run accepted.", "Run finished. fail"]);
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await expect(
    page
      .getByRole("navigation", { name: "Workspace" })
      .getByRole("button", { name: /fail/i })
      .first(),
  ).toBeVisible();
  await page.goBack();
  await expect(button(page, "Run test")).toBeVisible();
  await page.goForward();
  await expect(button(page, "Set up rerun")).toBeVisible();
  await expect(status).toBeEmpty();
  expect(
    announcements.filter((a) => a.startsWith("Run finished")),
  ).toHaveLength(1);
});
test("suite announcement waits for all original results even when the first run passes", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "booking" } })
  ).json();
  // Open the passing member first, then release the real mixed result.
  const path = "/api/runs/" + ids[1];
  await expect
    .poll(async () => (await (await request.get(path)).json()).verdict)
    .toBe("pass");
  await page.route("**/api/runs", (r) =>
    r.request().method() === "POST"
      ? r.fulfill({ status: 202, json: { ids: [ids[1], ids[0]] } })
      : r.continue(),
  );
  let pending = true;
  await page.route("**" + path + "/verification", (r) =>
    pending
      ? r.fulfill({
          json: {
            passed: 1,
            failed: 0,
            incomplete: 0,
            pending: 1,
            decision: "pending",
            policy: "block",
          },
        })
      : r.continue(),
  );
  await page.goto("/");
  await page.getByRole("button", { name: /^booking/ }).click();
  await button(page, "Run suite").click();
  const status = page.getByRole("status", { name: "Run status" });
  await expect(button(page, "Set up rerun")).toBeVisible();
  await expect(status).toHaveText("Suite running. 1 of 2 finished.");
  await button(page, "Rejudge").click();
  await expect(page.getByLabel("Grading version")).toHaveValue("1");
  await expect(status).toHaveText("Suite running. 1 of 2 finished.");
  pending = false;
  await expect(status).toHaveText(
    "Suite finished. 1 passed, 1 failed, 0 incomplete.",
  );
  await page.goBack();
  await expect(status).toBeEmpty();
});

test("phone composer follows five replies and protects the final unsent turn", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 740 });
  await page.goto("/");
  const b = (name: string) => button(page, name);
  await b("Interactive").click();
  await b("Start session").click();
  const message = page.getByLabel("Caller message");
  for (let i = 1; i <= 5; i++) {
    await message.fill("Test message " + i);
    await b("Send").click();
    await expect(
      page.getByText("Test message " + i, { exact: true }),
    ).toBeVisible();
    await expect(message).toBeFocused();
    await expect(message).toBeInViewport({ ratio: 1 });
    await expect(b("End and evaluate")).toBeInViewport();
  }
  const thread = page.getByRole("region", { name: "Conversation" });
  await thread.evaluate((el) => (el.scrollTop = 0));
  const latest = b("Jump to latest reply");
  await expect(latest).toBeVisible();
  const id = new URL(page.url()).hash.slice(1);
  expect(
    (
      await page.request.post("/api/runs/" + id + "/turn", {
        data: { text: "External update" },
      })
    ).ok(),
  ).toBeTruthy();
  await expect(
    thread.getByText("External update", { exact: true }),
  ).toBeAttached();
  expect(await thread.evaluate((el) => el.scrollTop)).toBe(0);
  await latest.click();
  await expect(latest).toHaveCount(0);
  await expect(message).toBeFocused();
  await message.fill("Keep my draft");
  await b("End and evaluate").click();
  await b("Keep editing").click();
  await expect(message).toHaveValue("Keep my draft");
  await b("End and evaluate").click();
  await b("Discard and evaluate").click();
  await expect(b("Set up rerun")).toBeEnabled();
  await expect(b("Discard unsent message")).toHaveCount(0);
});
test("a capacity retry preserves the key and an unknown selection ends retries", async ({
  page,
}) => {
  const bodies: unknown[] = [];
  await page.route("**/api/runs", async (r) => {
    if (r.request().method() !== "POST") return r.continue();
    bodies.push(r.request().postDataJSON());
    await r.fulfill({
      status: 422,
      json:
        bodies.length === 1
          ? { reason: "queue_full", detail: "Run queue full." }
          : {
              reason: "unknown_selection",
              detail: "Choose a scenario or suite from the current project.",
            },
    });
  });
  await page.goto("/");
  await button(page, "Run test").click();
  await expect(page.getByRole("alert")).toContainText("Wait for active runs");
  await expect(button(page, "Check status")).toHaveCount(0);
  await button(page, "Retry same request").click();
  await expect(page.getByRole("alert")).toContainText("Choose a scenario");
  await expect(button(page, "Retry same request")).toHaveCount(0);
  expect(bodies).toHaveLength(2);
  expect(bodies[1]).toEqual(bodies[0]);
  expect(
    await page.evaluate(() => sessionStorage.getItem("pendingLaunch")),
  ).toBeNull();
});
test("scripted persona and unavailable Apple recognition block incompatible starts", async ({
  page,
  request,
}) => {
  const p: Project = await (await request.get("/api/project")).json();
  p.definition.scenarios[0].persona = "Caller";
  delete p.caller;
  p.targets.test = {
    ...p.targets.demo,
    mode: "audio",
    speech: {
      stt: [
        {
          name: "default",
          provider: "apple",
          model: "",
          voice: "",
          launch_issue: "Apple recognition unavailable",
        },
        { name: "hosted", provider: "apple", model: "whisper", voice: "" },
      ],
    },
  };
  p.speech_issue = "Apple recognition unavailable";
  p.targets.busy = {
    ...p.targets.demo,
    launch_issue: "A call is already running.",
  };
  let posts = 0;
  await page.route("**/api/project", (r) => r.fulfill({ json: p }));
  await page.route("**/api/runs", (r) => {
    if (r.request().method() === "POST") posts++;
    return r.fulfill({ json: [] });
  });
  await page.goto("/");
  await expect(button(page, "Run test")).toBeDisabled();
  await expect(page.getByText(/This persona needs/)).toBeVisible();
  await button(page, "Interactive").click();
  await expect(button(page, "Start session")).toBeEnabled();
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption("test");
  await expect(button(page, "Start session")).toBeDisabled();
  await expect(page.getByText(/Apple recognition unavailable/)).toBeVisible();
  await page.getByLabel("Reply transcription").selectOption("hosted");
  await expect(button(page, "Start session")).toBeEnabled();
  await expect(page.getByText(/Apple recognition unavailable/)).toHaveCount(0);
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption("busy");
  await expect(button(page, "Start session")).toBeDisabled();
  await expect(page.getByText("A call is already running.")).toBeVisible();
  expect(posts).toBe(0);
});
test("form previews comment loss and malformed YAML keeps a source location", async ({
  page,
  request,
}) => {
  const p = await (await request.get("/api/project")).json();
  const restore = async (source: string) => {
    const revision = (await (await request.get("/api/project")).json())
      .revision;
    expect(
      (await request.put("/api/project", { data: { source, revision } })).ok(),
    ).toBeTruthy();
  };
  await restore("# note\n" + p.source);
  try {
    await page.goto("/");
    await button(page, "Edit").click();
    await page.getByLabel("Name", { exact: true }).fill("A new name");
    await button(page, "Save changes").click();
    await expect(page.getByRole("dialog")).toContainText("removes comments");
    await expect(button(page, "Save changes")).toHaveAccessibleDescription(
      "Saving the form reformats studio.yaml and removes comments.",
    );
    await button(page, "Back to edit").click();
    await openSections(page);
    await page.getByLabel("Required pass rate (%)").fill("0");
    await button(page, "Save changes").press("Enter");
    await expect(page.getByRole("heading", { name: /above 0%/ })).toBeFocused();
    await button(page, "Project YAML").press("Enter");
    await expect(page.getByText(/^Project source/)).toBeVisible();
    await page.keyboard.press("Tab");
    const source = page.getByLabel("Project source");
    await expect(source).toBeFocused();
    await expect(source).toHaveAccessibleDescription(
      /whole file.*Unsaved Form/,
    );
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("version: [");
    await expect(source).toHaveValue("version: [");
    await button(page, "Preview").click();
    await expect(
      page.getByRole("heading", { name: /at line [0-9]/ }),
    ).toBeFocused();
    await expect(page.getByText("YAML diagnostics")).toBeVisible();
  } finally {
    await restore(p.source);
  }
});
test("denied microphone during speech offers an available retry and no phantom send", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", {
      data: { selection: "confirm", manual: true },
    })
  ).json();
  const path = "/api/runs/" + ids[0];
  try {
    await expect
      .poll(async () => (await (await request.get(path)).json()).execution)
      .toBe("waiting");
    const run = await (await request.get(path)).json();
    await page.route("**" + path + "/events", (r) => r.abort());
    await page.route("**" + path, (r) =>
      r.fulfill({
        json: {
          ...run,
          execution: "running",
          live: { window: "1".repeat(32), turn: 2 },
        },
      }),
    );
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = async () => {
        throw new DOMException("denied", "NotAllowedError");
      };
    });
    let posts = 0;
    page.on("request", (r) => {
      if (r.method() === "POST") posts++;
    });
    await page.goto("/#" + ids[0]);
    await expect(page.getByText(/Record a temporary clip/)).toContainText(
      "Call recording is off",
    );
    await button(page, "Record reply").click();
    await expect(page.getByRole("alert")).toContainText(
      "type when the agent finishes",
    );
    await expect(button(page, "Record reply")).toBeEnabled();
    await expect(page.getByLabel("Caller message")).toHaveCount(0);
    await expect(page.getByText(/interrupt now/i)).toHaveCount(0);
    expect(posts).toBe(0);
  } finally {
    await request.post(path + "/cancel", { data: {} });
  }
});

test("form errors name the invalid check and accept Unicode at the server limit", async ({
  page,
}) => {
  await page.goto("/");
  await button(page, "Edit").click();
  await openSections(page);
  await page.getByLabel("Turn 1", { exact: true }).fill("🚀".repeat(8000));
  const names = page.getByLabel("Check name", { exact: true });
  await names.nth(1).fill(await names.first().inputValue());
  await page
    .getByRole("combobox", { name: "Rule", exact: true })
    .first()
    .selectOption("latency");
  await page
    .getByRole("spinbutton", { name: "Turn", exact: true })
    .first()
    .fill("51");
  await button(page, "Preview").click();
  const corrections = page.getByRole("group", { name: "Correct these fields" });
  await expect(corrections.getByRole("button")).toHaveCount(3);
  await expect(corrections).toContainText("unique check name");
  await expect(corrections).toContainText("milliseconds");
  await corrections.getByRole("button", { name: /turn from 1 to 50/ }).click();
  await expect(
    page.getByRole("spinbutton", { name: "Turn", exact: true }).first(),
  ).toBeFocused();
});
test("a stale YAML edit shows the revision conflict directly and retains the source", async ({
  page,
}) => {
  let requests = 0;
  const pending = Promise.withResolvers<void>();
  await page.route("**/api/project/preview", async (r) => {
    requests++;
    await pending.promise;
    await r.fulfill({
      status: 422,
      json: { detail: "The file changed. Reload before saving." },
    });
  });
  await page.goto("/");
  await button(page, "Edit").click();
  await button(page, "Project YAML").click();
  const source = page.getByLabel("Project source");
  const text = (await source.inputValue()) + "\n# my edits";
  await source.fill(text);
  const preview = button(page, "Preview");
  await preview.press("Enter");
  try {
    await expect(preview).toBeDisabled();
    await expect(preview).toBeFocused();
    await expect(button(page, "Save changes")).toBeDisabled();
    await page.keyboard.press("Enter");
  } finally {
    pending.resolve();
  }
  await expect(
    page.getByRole("heading", {
      name: "The file changed. Reload before saving.",
    }),
  ).toBeFocused();
  expect(requests).toBe(1);
  await expect(source).toHaveValue(text);
});

test("cancelling a recording distinguishes pending audio from saved evidence", async ({
  page,
  request,
}) => {
  const { targets } = await (await request.get("/api/project")).json();
  test.skip(!targets.websocket, "Requires voice extra");
  await page.setViewportSize({ width: 375, height: 740 });
  await page.goto("/");
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption("websocket");
  await button(page, "Interactive").click();
  const warning = page.getByText(
    /Cancelling discards the pending call recording/,
  );
  await expect(warning).toHaveCount(0);
  await page.getByRole("checkbox", { name: /Save call audio/ }).press("Space");
  await expect(warning).toBeVisible();
  await button(page, "Start session").click();
  await page.waitForURL(/#[a-f0-9]+$/);
  const path = "/api/runs/" + new URL(page.url()).hash.slice(1);
  const read = async () => (await request.get(path)).json();
  try {
    await expect(page.getByText(/Call recording is on/)).toContainText(
      "after the attempt completes",
      { timeout: 20000 },
    );
    expect((await read()).attempts[0].recording).toBe("pending");
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme });
      await button(page, "Cancel run").press("Enter");
      const dialog = page.getByRole("dialog");
      await expect(dialog).toContainText("Saved transcript");
      await expect(dialog).toContainText(
        "Recordings from completed attempts stay",
      );
      await expect(dialog).toContainText(
        "Any pending recording will be discarded",
      );
      await expect(button(page, "Confirm cancellation")).toBeInViewport();
      await page.keyboard.press("Tab");
      await expect(button(page, "Keep running")).toBeFocused();
      if (colorScheme === "light") await page.keyboard.press("Enter");
    }
    await button(page, "Confirm cancellation").press("Enter");
    await expect
      .poll(async () => (await read()).attempts[0].recording)
      .toBe("unavailable");
    expect((await read()).execution).toBe("cancelled");
  } finally {
    if ((await read()).busy) await request.post(path + "/cancel", { data: {} });
  }
});

for (const enabled of [false, true]) {
  test(
    "SIP cancellation with hangup " + (enabled ? "enabled" : "disabled"),
    async ({ page, request }) => {
      const { ids } = await (
        await request.post("/api/runs", { data: { selection: "confirm" } })
      ).json();
      const path = "/api/runs/" + ids[0];
      await expect
        .poll(async () => (await (await request.get(path)).json()).busy)
        .toBe(false);
      const run = await (await request.get(path)).json();
      Object.assign(run, {
        target: "livekit-sip",
        mode: "telephony",
        busy: true,
        execution: enabled ? "queued" : "running",
        attempts: [],
        grades: [],
        sip_hangup_on_cancel: enabled,
        record: true,
      });
      await page.route("**" + path + "/events", (route) => route.abort());
      await page.route("**" + path, (route) => route.fulfill({ json: run }));
      await page.route("**" + path + "/cancel", (route) => {
        run.execution = "cancelled";
        run.busy = false;
        if (enabled) run.sip_disconnected = true;
        else
          run.error =
            "The SIP call may still be active. Check the carrier and end the call if needed.";
        return route.fulfill({ json: { id: run.id } });
      });
      await page.setViewportSize({ width: 320, height: 640 });
      await page.goto("/#" + ids[0]);
      const cancel = button(page, "Cancel run");
      const confirm = button(
        page,
        enabled ? "Cancel and hang up" : "Confirm cancellation",
      );
      for (const colorScheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme });
        await cancel.press("Enter");
        const dialog = page.getByRole("dialog");
        await expect(dialog).toContainText(
          enabled
            ? "disconnect the verified SIP participant"
            : "SIP call may stay active",
        );
        await expect(dialog).toContainText("pending recording");
        expect(
          await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth),
        ).toBeTruthy();
        await page.keyboard.press("Tab");
        await expect(button(page, "Keep running")).toBeFocused();
        await page.keyboard.press("Tab");
        await expect(confirm).toBeFocused();
        await page.screenshot({
          path: "test-results/sip-" + enabled + "-" + colorScheme + ".png",
        });
        if (colorScheme === "light") {
          await page.keyboard.press("Escape");
          await expect(cancel).toBeFocused();
        }
      }
      await page.keyboard.press("Enter");
      await expect(
        page.getByText(
          enabled
            ? /SIP participant left LiveKit/
            : /SIP call may still be active/,
        ),
      ).toBeVisible();
      if (enabled) {
        const status = page
          .getByRole("status")
          .filter({ hasText: "SIP participant left LiveKit" });
        await expect(status).toContainText("Check with the carrier");
        for (const colorScheme of ["light", "dark"] as const) {
          await page.emulateMedia({ colorScheme });
          for (const confirmed of [false, true]) {
            run.twilio_end_confirmed = confirmed;
            await page.reload();
            await expect(status).toContainText(
              confirmed
                ? "Twilio confirmed this call leg ended"
                : "Check the call in Twilio now",
            );
            expect(
              await status.evaluate((el) => el.scrollWidth <= el.clientWidth),
            ).toBe(true);
          }
        }
      }
    },
  );
}

test("cancelling a rejudge stops grading and a suite start is visible from history", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const path = "/api/runs/" + ids[0];
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBe(false);
  const run = await (await request.get(path)).json();
  await page.route("**" + path + "/events", (route) => route.abort());
  await page.route("**" + path, (route) =>
    route.fulfill({ json: { ...run, busy: true, execution: "cancelled" } }),
  );
  await page.goto("/#" + ids[0]);
  await button(page, "Cancel run").click();
  await expect(page.getByRole("dialog")).toContainText(
    "Stop the current evaluation",
  );
  await button(page, "Keep running").click();
  await page.unroute("**" + path);
  await expect(button(page, "Set up rerun")).toBeEnabled();
  const release = Promise.withResolvers<void>();
  await page.route("**/api/runs", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    await release.promise;
    await route.fulfill({
      status: 422,
      json: { reason: "queue_full", detail: "Run queue full." },
    });
  });
  await page.getByRole("button", { name: /^booking/ }).click();
  await button(page, "Run suite").click();
  try {
    const status = page.getByRole("status", { name: "Run status" });
    await expect(status).toHaveText("Starting…");
    await expect(status).toBeInViewport();
    expect((await status.boundingBox())!.height).toBeGreaterThan(12);
  } finally {
    release.resolve();
  }
  await expect(button(page, "Prepare new launch")).toBeVisible();
});

test("Form keeps server validation details available", async ({ page }) => {
  await page.route("**/api/project/preview", (r) =>
    r.fulfill({
      status: 422,
      json: {
        reason: "invalid_project",
        detail: "scenarios List should have at most 100 items after validation",
      },
    }),
  );
  await page.goto("/");
  await button(page, "Edit").click();
  await button(page, "Preview").click();
  const feedback = page.getByRole("group", {
    name: /Check the scenario fields/,
  });
  await expect(feedback.getByRole("heading")).toBeFocused();
  await feedback.getByText("Validation details", { exact: true }).click();
  await expect(feedback.getByText(/100 items/)).toBeVisible();
});

test("interim speech follows the latest line and a stale poll still adds other runs", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", {
      data: { selection: "confirm", manual: true },
    })
  ).json();
  const path = "/api/runs/" + ids[0];
  const waiting = Promise.withResolvers<void>();
  const release = Promise.withResolvers<void>();
  try {
    await expect
      .poll(async () => (await (await request.get(path)).json()).execution)
      .toBe("waiting");
    const snapshot = await (await request.get(path)).json();
    const rows = await (await request.get("/api/runs")).json();
    let reads = 0;
    await page.route("**/api/runs", async (r) => {
      reads++;
      if (reads === 1) return r.fulfill({ json: rows });
      // Only the in-flight poll can supply the other client's run.
      if (reads > 2) return r.abort();
      waiting.resolve();
      await release.promise;
      return r.fulfill({
        json: [
          { ...rows[0], id: "a".repeat(32), name: "Another client launched" },
          ...rows,
        ],
      });
    });
    await page.route("**" + path, (r) => r.fulfill({ json: snapshot }));
    await page.addInitScript(() => {
      window.EventSource = class extends EventTarget {
        onmessage = null;
        constructor() {
          super();
          Object.assign(window, { source: this });
        }
        close() {}
      } as unknown as typeof EventSource;
    });
    await page.setViewportSize({ width: 375, height: 740 });
    await page.goto("/#" + ids[0]);
    await waiting.promise;
    const emit = (text: string) =>
      page.evaluate(
        (data) => {
          Reflect.get(window, "source").onmessage({
            data: JSON.stringify(data),
          });
        },
        { ...snapshot, partial_recognition: { text, turn: 1, attempt: 1 } },
      );
    const thread = page.getByRole("region", { name: "Conversation" });
    await emit("first partial");
    await expect(thread).toContainText("first partial");
    await emit("more interim speech ".repeat(120) + "last word");
    await expect(thread).toContainText("last word");
    expect(
      await thread.evaluate(
        (el) => el.scrollHeight - el.clientHeight - el.scrollTop,
      ),
    ).toBeLessThan(2);
    await thread.evaluate((el) => (el.scrollTop = 0));
    await expect(button(page, "Jump to latest reply")).toBeVisible();
    await emit("another interim ".repeat(120) + "last word");
    await expect(thread).toContainText("another interim");
    expect(await thread.evaluate((el) => el.scrollTop)).toBe(0);
    await page.setViewportSize({ width: 1280, height: 800 });
    release.resolve();
    await expect(page.getByText("Another client launched")).toBeVisible();
    await expect(thread).toContainText("last word");
    const current = page.locator('nav [aria-current="page"]');
    await expect(current).toContainText("Running");
    await request.post(path + "/cancel", { data: {} });
    await expect
      .poll(async () => (await (await request.get(path)).json()).busy)
      .toBeFalsy();
    await page.evaluate(
      (run) => {
        Reflect.get(window, "source").onmessage({ data: JSON.stringify(run) });
      },
      await (await request.get(path)).json(),
    );
    await expect(current).toContainText("Cancelled");
  } finally {
    release.resolve();
    await request.post(path + "/cancel", { data: {} });
  }
});
