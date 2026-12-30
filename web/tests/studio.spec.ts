import { test, expect } from "@playwright/test";
test("review a failure, verify the fix and compare it", async ({ page }) => {
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await expect(button("Run test")).toBeEnabled();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: "test-results/setup.png" });
  await button("Run test").click();
  await expect(
    page.getByText("Expected day = Friday. Received Thursday.").first(),
  ).toBeVisible();
  await page.getByRole("button", { name: /Book the requested day/ }).click();
  await expect(page.locator("#event-4 .match")).toBeVisible();
  await button("Pin this run").click();
  await expect(page.getByText("This run is pinned.")).toBeVisible();
  await button("Settings").click();
  await button("Preferences").click();
  await button("Dark").click();
  await page.keyboard.press("Escape");
  await page.screenshot({ path: "test-results/review.png" });
  await button("Set up rerun").click();
  await page
    .getByRole("combobox", { name: "Target" })
    .selectOption("demo-fixed");
  await button("Run test").click();
  await button("Compare with pinned run").click();
  await expect(page.getByText("fail → pass", { exact: true })).toBeVisible();
  await button("Rejudge").click();
  await expect(page.getByLabel("Grading version")).toBeVisible();
});
test("mobile interactive caller and editor", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await btn("Edit").click();
  await page
    .getByLabel("Turn 1", { exact: true })
    .fill("Can I move this appointment?");
  await btn("Save changes").click();
  await expect(page.getByText("Can I move this appointment?")).toBeVisible();
  await page.screenshot({ path: "test-results/mobile.png", fullPage: true });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await btn("Interactive").click();
  await btn("Start session").click();
  await page.getByLabel("Caller message").fill("Please move my appointment");
  await expect(btn("Record")).toHaveCount(0);
  await btn("Send").click();
  await expect(page.getByText(/Of course/)).toBeVisible();
  await btn("End and evaluate").click();
  await expect(btn("Set up rerun")).toBeVisible();
  await btn("Toggle navigation").click();
  await expect(page.getByLabel("Search workspace")).toBeVisible();
});
test("observe an external session", async ({ page, request }) => {
  await page.goto("/");
  await page.getByLabel("Follow", { exact: true }).check();
  const launch = await request.post("/api/runs", {
    data: { selection: "confirm", manual: true },
  });
  const { ids } = await launch.json();
  await expect(page).toHaveURL(new RegExp(ids[0]));
  await expect(page.getByLabel("Caller message")).toBeVisible();
  await page.getByRole("button", { name: "Cancel run", exact: true }).click();
  await page.getByRole("button", { name: "Confirm cancellation" }).click();
  await expect(page.getByText("cancelled", { exact: true })).toBeVisible();
  await expect
    .poll(async () => {
      const run = await (await request.get("/api/runs/" + ids[0])).json();
      return [run.execution, run.grades[0]?.verdict];
    })
    .toEqual(["cancelled", "inconclusive"]);
});

for (const scheme of ["dark", "light"] as const)
  test("contrast and keyboard access in " + scheme, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Run test" })).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("button", { name: "Skip to main" }),
    ).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("button", { name: "Workspaces", exact: true }),
    ).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("link", { name: "Docs", exact: true }),
    ).toBeFocused();
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await page.getByRole("button", { name: "Add account" }).click();
    await page.getByLabel("Profile name").fill("qa");
    await page.keyboard.press("Escape");
    await expect(
      page.getByRole("button", { name: "Discard changes" }),
    ).toBeVisible();
    const ratios = await page.evaluate(() => {
      function lum(rgb: string) {
        const [r, g, b] = rgb
          .match(/[0-9.]+/g)!
          .slice(0, 3)
          .map((v) => Number(v) / 255)
          .map((v) =>
            v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
          );
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      }
      return [
        "body",
        ".kicker",
        ".muted",
        ".btn-ghost",
        ".btn-primary",
        ".btn-error",
        ".seg button",
        ".input",
        ".select",
        ".caller",
      ].map((s) => {
        const el = document.querySelector(s)!;
        const style = getComputedStyle(el);
        let ancestor: Element | null = el;
        while (
          ancestor &&
          getComputedStyle(ancestor).backgroundColor === "rgba(0, 0, 0, 0)"
        )
          ancestor = ancestor.parentElement;
        // Resolve color-mix results in the browser's sRGB canvas.
        const ctx = document.createElement("canvas").getContext("2d")!;
        ctx.fillStyle = getComputedStyle(
          ancestor ?? document.body,
        ).backgroundColor;
        ctx.fillRect(0, 0, 1, 1);
        const bg = Array.from(
          ctx.getImageData(0, 0, 1, 1).data.slice(0, 3),
        ).join(",");
        const [a, b] = [lum(style.color), lum(bg)].sort((a, b) => a - b);
        return { s, ratio: (b + 0.05) / (a + 0.05) };
      });
    });
    for (const { s, ratio } of ratios)
      expect(ratio, s).toBeGreaterThanOrEqual(4.5);
  });

import { execFile } from "node:child_process";
import { promisify } from "node:util";
test("MCP, REST, browser and CLI share the same evidence", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByLabel("Follow", { exact: true }).check();
  const { stdout } = await promisify(execFile)("../.venv/bin/python", [
    "tests/mcp_run.py",
  ]);
  const evidence = JSON.parse(stdout);
  expect(await (await request.get("/api/runs/" + evidence.id)).json()).toEqual(
    evidence,
  );
  await expect(page).toHaveURL(new RegExp(evidence.id));
  await expect(page.locator("#event-4")).toContainText("Thursday");
  await expect(
    page.getByText("Expected day = Friday. Received Thursday.").first(),
  ).toBeVisible();
});

test("removing a suite remotely disables an open launch dialog", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: /^booking/ }).click();
  const p = await (await request.get("/api/project")).json();
  try {
    const result = await request.put("/api/project", {
      data: {
        revision: p.revision,
        definition: { ...p.definition, suites: {} },
      },
    });
    expect(result.ok()).toBeTruthy();
    await expect(page.getByText(/This suite was removed/)).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Run suite", exact: true }),
    ).toBeDisabled();
  } finally {
    const latest = await (await request.get("/api/project")).json();
    await request.put("/api/project", {
      data: { revision: latest.revision, source: p.source },
    });
  }
});
test("late responses cannot replace another session", async ({
  page,
  request,
}) => {
  const ids = [];
  for (const selection of ["reschedule", "confirm"]) {
    const reply = await request.post("/api/runs", { data: { selection } });
    ids.push((await reply.json()).ids[0]);
  }
  await page.goto("/#" + ids[0]);
  const pin = page.getByRole("button", { name: "Pin this run" });
  await expect(pin).toBeVisible();
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/pin?*", async (route) => {
    const response = await route.fetch();
    await wait;
    await route.fulfill({ response });
  });
  const started = page.waitForRequest((req) => req.url().includes("/pin?"));
  await pin.click();
  await started;
  await page
    .getByRole("navigation")
    .getByRole("button", { name: /Confirm an existing booking/ })
    .nth(1)
    .click();
  await expect(page).toHaveURL(new RegExp(ids[1]));
  release();
  await expect(page.getByRole("button", { name: "Rejudge" })).toBeEnabled();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Confirm an existing booking",
  );
});

test("Back and Forward restore the scenario and run from browser history", async ({
  page,
}) => {
  await page.goto("/");
  const runTest = page.getByRole("button", { name: "Run test", exact: true });
  await runTest.click();
  const rejudge = page.getByRole("button", { name: "Rejudge" });
  await expect(rejudge).toBeVisible();
  const url = page.url();
  const follow = page.getByLabel("Follow", { exact: true });
  await follow.check();
  await page.goBack();
  await expect(page).toHaveURL("/");
  await expect(runTest).toBeVisible();
  await expect(follow).not.toBeChecked();
  await page.goForward();
  await expect(page).toHaveURL(url);
  await expect(rejudge).toBeVisible();
  await expect(page.locator("#event-4")).toContainText("Thursday");

  const title = page.getByRole("heading", { level: 1 });
  const confirm = "Confirm an existing booking";
  await page.getByRole("button", { name: confirm, exact: true }).click();
  await expect(title).toHaveText(confirm);
  await page.goBack();
  await expect(rejudge).toBeVisible();
  await page.goBack();
  await expect(runTest).toBeVisible();
  await expect(title).toHaveText("Reschedule an appointment");
  await page.goForward();
  await expect(rejudge).toBeVisible();
  await page.goForward();
  await expect(title).toHaveText(confirm);
});

test("each grading version shows its own threshold", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  // Hold the original settings in this tab while another client edits the test.
  const original = JSON.stringify(project);
  await page.route("**/api/project", (route) =>
    route.fulfill({ body: original, contentType: "application/json" }),
  );
  await page.goto("/");
  await page.getByRole("button", { name: "Run test", exact: true }).click();
  const rejudge = page.getByRole("button", { name: "Rejudge" });
  await expect(rejudge).toBeVisible();
  const threshold = page.getByText(/% required/);
  await expect(threshold).toContainText("100% required");
  try {
    project.definition.scenarios[0].threshold = 0.5;
    const response = await request.put("/api/project", {
      data: { revision: project.revision, definition: project.definition },
    });
    expect(response.ok()).toBeTruthy();
    await rejudge.click();
    await expect(page.getByRole("alert")).toContainText(
      "Grading settings changed",
    );
    await expect(page.getByLabel("Grading version")).toHaveCount(0);
    await page.unroute("**/api/project");
    await page.reload();
    await rejudge.click();
    const version = page.getByLabel("Grading version");
    await expect(version).toHaveValue("1");
    await expect(threshold).toContainText("50% required");
    await version.selectOption("0");
    await expect(threshold).toContainText("100% required");
    await version.selectOption("1");
    await expect(threshold).toContainText("50% required");
  } finally {
    const latest = await (await request.get("/api/project")).json();
    const result = await request.put("/api/project", {
      data: { revision: latest.revision, source: project.source },
    });
    expect(result.ok()).toBeTruthy();
  }
});

test("an interrupted rejudge identifies the previous grade in history and detail", async ({
  page,
  request,
}) => {
  const launched = await request.post("/api/runs", {
    data: { selection: "confirm" },
  });
  const [id] = (await launched.json()).ids;
  const path = "/api/runs/" + id;
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBeFalsy();
  const grading_error = "Rejudging cancelled. No new grade was saved.";
  await page.route("**/api/runs", async (route) => {
    const response = await route.fetch();
    const rows = await response.json();
    rows.find((row: { id: string }) => row.id === id).grading_error =
      grading_error;
    await route.fulfill({ response, json: rows });
  });
  await page.route("**" + path, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), grading_error },
    });
  });
  await page.goto("/#" + id);
  await expect(page.getByRole("alert")).toHaveText(grading_error);
  await expect(
    page.getByRole("navigation").getByText("Grading interrupted"),
  ).toBeVisible();
});

test("a delayed launch cannot undo Back between scenarios", async ({
  page,
}) => {
  await page.goto("/");
  const confirm = "Confirm an existing booking";
  await page.getByRole("button", { name: confirm, exact: true }).click();
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/runs", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    await wait;
    await route.fulfill({ response });
  });
  const runTest = page.getByRole("button", { name: "Run test", exact: true });
  const started = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/api/runs"),
  );
  await runTest.click();
  await started;
  await page.goBack();
  const title = page.getByRole("heading", { level: 1 });
  await expect(title).toHaveText("Reschedule an appointment");
  release();
  await expect(runTest).toBeEnabled();
  await expect(page).toHaveURL("/");
  await page.goForward();
  await expect(title).toHaveText(confirm);
  await expect(runTest).toBeEnabled();
});

test("voice options follow target capabilities and Set up rerun restores the profiles", async ({
  page,
  request,
}) => {
  const catalog = await (await request.get("/api/project")).json();
  const tts = [
    { name: "mac", provider: "apple", voice: "Samantha", model: "" },
    { name: "local", provider: "localhost", voice: "Alex", model: "synth" },
  ];
  const stt = [
    { name: "local", provider: "localhost", voice: "", model: "whisper" },
    { name: "cloud", provider: "deepgram", voice: "", model: "nova-3" },
  ];
  const audio = {
    version: "1",
    mode: "audio",
    tools: "external",
    speech: { tts },
  };
  catalog.targets["pipecat-audio"] = audio;
  catalog.targets["pipecat-speech"] = { ...audio, speech: { tts, stt } };
  await page.route("**/api/project", (route) =>
    route.fulfill({ json: catalog }),
  );
  const id = "a".repeat(32);
  const recordings = "/api/runs/" + id + "/recordings/";
  const attempts = [
    { events: [], execution: "completed", recording: "available" },
    { events: [], execution: "completed", recording: "available" },
    {
      events: [],
      execution: "completed",
      recording: "unavailable",
      recording_error: "Recording exceeded the 128 MiB limit.",
    },
  ];
  await page.route("**" + recordings + "2/delete", (route) => {
    attempts[1].recording = "deleted";
    return route.fulfill({ json: { deleted: true } });
  });
  await page.route("**" + recordings + "1", (route) =>
    route.fulfill({ status: 404 }),
  );
  await page.route("**" + recordings + "2", (route) =>
    route.fulfill({ status: 404 }),
  );
  await page.route("**/api/runs/" + id, (route) =>
    route.fulfill({
      json: {
        id,
        target: "pipecat-speech",
        scenario: catalog.definition.scenarios[0],
        revision: catalog.revision,
        speech: { tts: tts[1], stt: stt[1] },
        execution: "error",
        verdict: "inconclusive",
        attempts,
        grades: [],
        started: new Date().toISOString(),
        actor: "web",
        mode: "audio",
        tool_policy: "external",
        busy: false,
      },
    }),
  );
  await page.route("**/api/runs", (route) =>
    route.fulfill({
      json: route.request().method() === "POST" ? { ids: [id] } : [],
    }),
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const target = page.getByRole("combobox", { name: "Target", exact: true });
  const voice = page.getByLabel("Caller voice");
  const recognition = page.getByLabel("Reply transcription");
  await expect(target).toBeVisible();
  await expect(voice).toHaveCount(0);
  await target.selectOption("pipecat-audio");
  await expect(voice).toHaveValue("mac");
  await expect(recognition).toHaveCount(0);
  await voice.selectOption("local");
  const record = page.getByRole("checkbox", { name: /Save call audio/ });
  await expect(record).toHaveCount(0);
  await target.selectOption("pipecat-speech");
  await expect(record).not.toBeChecked();
  await record.press("Space");
  await expect(record).toBeChecked();
  await expect(recognition).toHaveValue("local");
  await recognition.selectOption("cloud");
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  const post = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/api/runs"),
  );
  await page.getByRole("button", { name: "Run test", exact: true }).click();
  expect((await post).postDataJSON()).toMatchObject({
    target: "pipecat-speech",
    tts: "local",
    stt: "cloud",
    record: true,
  });
  await expect(
    page.getByText(/Reply transcription · cloud · nova-3/),
  ).toBeVisible();
  const player = page.locator("audio");
  await expect(player).toHaveAttribute("src", recordings + "1");
  await expect(page.getByText(/Couldn’t load the recording/)).toBeVisible();
  await page.getByLabel("Attempt", { exact: true }).selectOption("1");
  await expect(player).toHaveAttribute("src", recordings + "2");
  await expect(
    page.getByRole("link", { name: "Download WAV" }),
  ).toHaveAttribute("href", recordings + "2");
  page.once("dialog", (dialog) => dialog.dismiss());
  const remove = page.getByRole("button", { name: "Delete audio" });
  await remove.click();
  await expect(player).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await remove.click();
  await expect(page.getByText("Call audio deleted.")).toBeVisible();
  await expect(player).toHaveCount(0);
  await page.getByLabel("Attempt", { exact: true }).selectOption("2");
  await expect(
    page.getByText("Recording exceeded the 128 MiB limit."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Set up rerun" }).click();
  await expect(record).not.toBeChecked();
  await expect(voice).toHaveValue("local");
  await expect(recognition).toHaveValue("cloud");
});

test("the editor keeps the saved target and fractional pass rate visible", async ({
  page,
  request,
}) => {
  const read = async () => await (await request.get("/api/project")).json();
  const project = await read();
  const saved = {
    target: "constructor",
    threshold: 0.501,
    repeats: 2,
    mocks: { reschedule: { saved: false } },
  };
  Object.assign(project.definition.scenarios[0], saved);
  try {
    const response = await request.put("/api/project", {
      data: { revision: project.revision, definition: project.definition },
    });
    expect(response.ok()).toBeTruthy();
    await page.setViewportSize({ width: 360, height: 740 });
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/");
    await expect(page.getByText(/Target unavailable/)).toBeVisible();
    await expect(
      page.getByRole("combobox", { name: "Target", exact: true }),
    ).toHaveValue(saved.target);
    const edit = page.getByRole("button", { name: "Edit", exact: true });
    await edit.click();
    const target = page.getByLabel("Default target");
    const rate = page.getByLabel("Required pass rate");
    const save = page.getByRole("button", { name: "Save changes" });
    const dialog = page.getByRole("dialog");
    await expect(target).toHaveValue(saved.target);
    await expect(page.getByLabel("Responses (JSON)")).not.toBeEditable();
    await expect(rate).toHaveValue("50.1");
    await save.click();
    await expect(dialog).toBeHidden();
    expect((await read()).definition.scenarios[0]).toMatchObject(saved);
    await edit.click();
    await target.selectOption("demo-fixed");
    await rate.fill("0");
    await save.evaluate((button: HTMLButtonElement) => {
      document.getElementById("edit-attempts")!.closest("details")!.open =
        false;
      button.click();
    });
    const error = dialog.getByRole("heading", { name: /above 0%/ });
    await expect(error).toBeFocused();
    await save.press("Enter");
    await expect(error).toBeFocused();
    await expect(rate).toBeVisible();
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
    await rate.fill("0.7");
    await save.press("Enter");
    await expect(dialog).toBeHidden();
    expect((await read()).definition.scenarios[0]).toMatchObject({
      target: "demo-fixed",
      threshold: 0.007,
    });
    await edit.click();
    await expect(rate).toHaveValue("0.7");
  } finally {
    const result = await request.put("/api/project", {
      data: { revision: (await read()).revision, source: project.source },
    });
    expect(result.ok()).toBeTruthy();
  }
});

for (const theme of ["light", "dark"] as const) {
  test(
    "preview edits and preserve the draft in " + theme,
    async ({ page, request }) => {
      await page.emulateMedia({ colorScheme: theme });
      if (theme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      const read = async () => (await request.get("/api/project")).json();
      const original = await read();
      const btn = (name: string) =>
        page.getByRole("button", { name, exact: true });
      try {
        await page.goto("/");
        await btn("Edit").press("Enter");
        const turn = page.getByLabel("Turn 1", { exact: true });
        await turn.fill("Can I book Friday?");
        await btn("Preview").press("Enter");
        const dialog = page.getByRole("dialog", { name: "Preview changes" });
        const changes = dialog.getByRole("group", { name: "Proposed changes" });
        await expect(
          dialog.getByRole("heading", { name: "Change summary" }),
        ).toBeFocused();
        await expect(changes).toBeHidden();
        const lines = dialog.getByText("Line changes in studio.yaml");
        await page.keyboard.press("Tab");
        await expect(lines).toBeFocused();
        await lines.press("Enter");
        await expect(changes).toBeVisible();
        await expect(changes).toContainText("Can I book Friday?");
        expect((await read()).revision).toBe(original.revision);
        expect(
          await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        await dialog.screenshot({
          path: "test-results/preview-" + theme + ".png",
        });
        await btn("Back to edit").press("Enter");
        await expect(turn).toHaveValue("Can I book Friday?");
        await btn("Project YAML").press("Enter");
        const source = page.getByLabel("Project source");
        await source.fill(original.source + "\n# draft from YAML");
        await btn("Preview").press("Enter");
        await expect(dialog).toContainText("Review the file");
        await lines.press("Enter");
        await expect(changes).toContainText("+# draft from YAML");
        await expect(dialog).not.toContainText("Can I book Friday?");
        if (theme === "dark") {
          expect(
            (
              await request.put("/api/project", {
                data: {
                  revision: original.revision,
                  source: original.source + "\n# concurrent change",
                },
              })
            ).ok(),
          ).toBeTruthy();
          const pending = Promise.withResolvers<void>();
          await page.route("**/api/project", async (route) => {
            if (route.request().method() === "PUT") await pending.promise;
            await route.continue();
          });
          await btn("Save changes").press("Enter");
          try {
            await expect(btn("Back to edit")).toBeDisabled();
            await page.keyboard.press("Escape");
            await expect(dialog).toBeVisible();
          } finally {
            pending.resolve();
          }
          await expect(dialog.getByRole("alert")).toContainText("file changed");
          await page.keyboard.press("Escape");
          await expect(source).toHaveValue(
            original.source + "\n# draft from YAML",
          );
          expect((await read()).source).toContain("# concurrent change");
        } else {
          await btn("Save changes").press("Enter");
          await expect(dialog).toBeHidden();
          expect((await read()).source).toBe(
            original.source + "\n# draft from YAML",
          );
        }
      } finally {
        expect(
          (
            await request.put("/api/project", {
              data: {
                revision: (await read()).revision,
                source: original.source,
              },
            })
          ).ok(),
        ).toBeTruthy();
      }
    },
  );
}
