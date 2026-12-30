import {
  test,
  expect,
  type APIRequestContext,
  type Page,
} from "@playwright/test";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
async function launch(
  request: APIRequestContext,
  selection = "confirm",
  target = "demo",
  change = "",
) {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection, target, change } })
  ).json();
  const path = "/api/runs/" + ids[0];
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBeFalsy();
  return ids[0] as string;
}

test("an explicit link wins over the Follow startup preference", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  await launch(request);
  await page.addInitScript(() => (localStorage.home = "Follow runs"));
  await page.goto("/#" + id);
  await expect(button(page, "Set up rerun")).toBeVisible();
  await expect(page.getByLabel("Follow", { exact: true })).not.toBeChecked();
  await expect(page).toHaveURL("/#" + id);
});

test("Follow waits for triage and an explicit resumption", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  await page.goto("/#" + id);
  await page.getByLabel("Follow", { exact: true }).check();
  await button(page, "Add triage note").click();
  const note = page.getByLabel("Triage note", { exact: true });
  await note.fill("Keep this private");
  const other = await launch(request);
  const resume = button(page, "Resume Follow");
  await expect(resume).toBeVisible();
  await expect(page).toHaveURL("/#" + id);
  await expect(note).toHaveValue("Keep this private");
  await expect(note).toBeFocused();
  await expect(resume).toBeDisabled();
  await button(page, "Save note").click();
  await resume.click();
  await expect(page).toHaveURL("/#" + other);
});

test("an evidence link restores the historical grade, attempt and cited event", async ({
  page,
  request,
  context,
}) => {
  await context.grantPermissions(["clipboard-write", "clipboard-read"]);
  const id = await launch(request, "reschedule", "demo", "private ticket");
  await request.post("/api/runs/" + id + "/rejudge", { data: {} });
  await page.goto("/#" + id);
  const version = page.getByLabel("Grading version");
  await version.selectOption("0");
  await page.getByRole("button", { name: /Book the requested day/ }).click();
  await button(page, "Copy evidence link").click();
  const url = await page.evaluate(() => navigator.clipboard.readText());
  expect(url).toBe(
    new URL("/#" + id + "?grade=1&attempt=1&event=4", page.url()).href,
  );
  await page.goto("/");
  await page.goto(url);
  await expect(version).toHaveValue("0");
  await expect(page.locator("#event-4")).toBeFocused();
  await page.reload();
  await expect(version).toHaveValue("0");
  await page.goto(url.replace("event=4", "event=999"));
  await expect(page.getByRole("alert")).toContainText("unavailable");
  await page.goto(url.replace("grade=1", "grade=99"));
  await expect(page.getByRole("alert")).toContainText("unavailable");
});

test("two attempts keep distinct judgments and citations, and external grading marks them stale", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  const path = "/api/runs/" + id;
  const run = await (await request.get(path)).json();
  run.attempts.push(structuredClone(run.attempts[0]));
  const grade = run.grades[0];
  grade.attempts[0].checks[0].kind = "manual";
  grade.attempts.push(structuredClone(grade.attempts[0]));
  await page.route("**" + path, (r) => r.fulfill({ json: run }));
  await page.goto("/#" + id);
  const attempts = page.getByLabel("Attempt", { exact: true });
  const reason = page.getByRole("textbox", { name: "Reason", exact: true });
  const event = page.getByLabel("Supporting event");
  for (const i of [0, 1]) {
    await attempts.selectOption(String(i));
    await page.getByText("Review manually", { exact: true }).click();
    await reason.fill("Reason " + i);
    await event.selectOption(String(i + 1));
    await page
      .getByRole("combobox", { name: "Decision", exact: true })
      .selectOption("pass");
  }
  for (const i of [0, 1]) {
    await attempts.selectOption(String(i));
    await expect(reason).toHaveValue("Reason " + i);
    await expect(event).toHaveValue(String(i + 1));
  }
  run.grades.push(structuredClone(grade));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByText(/draft.*v1/i)).toBeVisible();
  await expect(button(page, "Save judgment")).toBeDisabled();
  await expect(reason).toHaveValue("Reason 1");
  await expect(page.getByLabel("Grading version")).toHaveValue("0");
  await button(page, "Discard draft").click();
  await expect(button(page, "Save judgment")).toHaveCount(0);
});

test("Back and the return action restore a failed Changes page and focus", async ({
  page,
  request,
}) => {
  const id = await launch(request, "reschedule", "demo", "private-filter");
  const row = (await (await request.get("/api/runs")).json())[0];
  await page.route("**/api/runs?*", (r) => {
    const q = new URL(r.request().url()).searchParams;
    const rows =
      q.get("metric") === "fail" && q.get("offset") === "100"
        ? [row]
        : Array.from({ length: 100 }, (_, i) => ({
            ...row,
            id: i.toString(16).padStart(32, "0"),
          }));
    return r.fulfill({ json: rows });
  });
  await page.goto("/");
  await button(page, "Changes").click();
  const input = page.getByLabel("Find a change");
  await input.fill("private-filter");
  await input.press("Enter");
  await page
    .getByRole("group", { name: "private-filter" })
    .getByRole("button", { name: /failed/ })
    .click();
  await button(page, "Next").click();
  const rowButton = page
    .getByRole("dialog")
    .getByRole("button", { name: new RegExp(id.slice(0, 8)) });
  for (const browser of [true, false]) {
    await rowButton.press("Enter");
    await expect(page).toHaveURL("/#" + id);
    if (browser) await page.goBack();
    else await button(page, "Back to Changes").click();
    await expect(rowButton).toBeFocused();
    await expect(page.getByLabel("Run filter")).toHaveValue("fail");
    await expect(page.getByText("Page 2", { exact: true })).toBeVisible();
    expect(page.url()).not.toContain("private-filter");
  }
});

test("pinned comparison reveals changed arguments on demand and opens each citation", async ({
  page,
  request,
}) => {
  const before = await launch(request, "reschedule");
  await request.post("/api/runs/" + before + "/pin?grade=1", { data: {} });
  await request.post("/api/runs/" + before + "/rejudge", { data: {} });
  const after = await launch(request, "reschedule", "demo-fixed");
  await page.goto("/");
  await openFromSearch(page, after);
  await page.setViewportSize({ width: 375, height: 760 });
  await button(page, "Compare with pinned run").click();
  const comparison = page.getByRole("region", { name: "Baseline comparison" });
  await expect(comparison.getByRole("heading").first()).toBeFocused();
  await expect(comparison).toContainText(before.slice(0, 8) + " · v1");
  await expect(comparison).not.toContainText("Thursday");
  await comparison
    .getByRole("button", { name: /Show changed arguments/ })
    .first()
    .click();
  await expect(comparison).toContainText("Thursday");
  await expect(comparison).toContainText("Friday");
  await expect(comparison).not.toContainText("10:00");
  await comparison.screenshot({ path: "test-results/changed-arguments.png" });
  await comparison
    .getByRole("link", { name: "Current event #4" })
    .first()
    .click();
  await expect(page.locator("#event-4")).toBeFocused();
  await expect(button(page, "Back to All runs")).toBeVisible();
  await comparison
    .getByRole("link", { name: "Current event #4" })
    .first()
    .press("Enter");
  await expect(page.locator("#event-4")).toBeFocused();
  await comparison
    .getByRole("link", { name: "Baseline event #4" })
    .first()
    .click();
  await expect(page).toHaveURL(
    new RegExp(before + "[?]grade=1&attempt=1&event=4"),
  );
  await expect(page.locator("#event-4")).toBeFocused();
  await expect(page.locator("#event-4")).toContainText("Thursday");
});

test("select a distinct launch by reference, target and time without pasting an ID", async ({
  page,
  request,
  context,
}) => {
  await context.grantPermissions(["clipboard-write", "clipboard-read"]);
  const first = await launch(request, "booking", "demo-fixed", "change-7");
  const second = await launch(request, "booking", "demo", "change-7");
  const current = await launch(request, "booking", "demo", "change-7");
  await page.goto("/#" + current);
  await button(page, "Compare launches").click();
  const picker = page.getByLabel("Recent launches");
  await expect(picker).toContainText(first.slice(0, 8));
  await expect(picker).toContainText(second.slice(0, 8));
  await expect(picker).not.toContainText(current.slice(0, 8));
  await expect(picker).toContainText("change-7");
  await expect(picker).toContainText("demo-fixed");
  await picker.selectOption(first);
  await button(page, "Compare").click();
  await expect(page.getByRole("dialog")).toContainText(
    "Baseline " + first.slice(0, 8),
  );
  await button(page, "Copy baseline ID").click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(first);
});

test("an open preview survives Follow, and a missing evidence version has a recovery action", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  await page.goto("/#" + id);
  await page.getByLabel("Follow", { exact: true }).check();
  await button(page, "Preview report").click();
  const other = await launch(request);
  await expect(page.locator("nav")).toContainText(other.slice(0, 8));
  await expect(page.getByRole("dialog")).toContainText("Preview only");
  await page.keyboard.press("Escape");
  await expect(button(page, "Resume Follow")).toBeEnabled();
  await page.goto("/#" + id + "?grade=99&attempt=1");
  await button(page, "Open latest result").click();
  await expect(page).toHaveURL("/#" + id);
  await expect(button(page, "Set up rerun")).toBeVisible();
});

test("unsaved calibration stays with its own grade and attempt", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  const path = "/api/runs/" + id;
  const run = await (await request.get(path)).json();
  run.attempts.push(structuredClone(run.attempts[0]));
  const grade = run.grades[0];
  const check = grade.attempts[0].checks[0];
  check.kind = "judge";
  grade.attempts.push(structuredClone(grade.attempts[0]));
  run.grades.push(structuredClone(grade));
  run.calibration = run.grades.map(() => ({
    total: 2,
    labeled: 0,
    rows: [1, 2].map((attempt) => ({
      attempt,
      check: check.name,
      expected: "unset",
    })),
  }));
  await page.route("**" + path, (r) => r.fulfill({ json: run }));
  await page.goto("/#" + id);
  const attempts = page.getByLabel("Attempt", { exact: true });
  const input = page.getByRole("combobox", { name: /Reference outcome/ });
  await input.selectOption("pass");
  await attempts.selectOption("1");
  await expect(input).toHaveValue("unset");
  await input.selectOption("fail");
  const grades = page.getByLabel("Grading version");
  await grades.selectOption("0");
  await expect(input).toHaveValue("unset");
  await grades.selectOption("1");
  await expect(input).toHaveValue("fail");
  await attempts.selectOption("0");
  await expect(input).toHaveValue("pass");
  run.calibration[1].rows[0].expected = "fail";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByRole("alert")).toContainText("Reference changed");
  await expect(button(page, "Save reference")).toBeDisabled();
  await button(page, "Discard draft").click();
  await expect(input).toHaveValue("fail");
});

test("a missing result offers a visible recovery path", async ({
  page,
  request,
}) => {
  const id = await launch(request, "confirm", "demo", "removed-row");
  let removed = false;
  const row = (await (await request.get("/api/runs")).json())[0];
  await page.route("**/api/runs?*", (r) =>
    r.fulfill({ json: removed ? [] : [row] }),
  );
  await page.goto("/");
  await page.getByLabel("Search workspace").fill("removed-row");
  await button(page, "Search all runs").click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /removed-row/ })
    .click();
  removed = true;
  await page.goBack();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("no longer");
  await expect(dialog.getByRole("searchbox")).toBeFocused();
});

test("historical review pauses Follow and keeps a manual copy fallback at enlarged text", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  await request.post("/api/runs/" + id + "/rejudge", { data: {} });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "clipboard", { value: undefined }),
  );
  await page.goto("/#" + id + "?grade=1&attempt=1");
  await page.getByLabel("Follow", { exact: true }).check();
  const next = await launch(request);
  const resume = button(page, "Resume Follow");
  await expect(resume).toBeEnabled();
  await expect(page.getByLabel("Grading version")).toHaveValue("0");
  await page.setViewportSize({ width: 320, height: 740 });
  await page.evaluate(() => (document.documentElement.style.fontSize = "200%"));
  await button(page, "Copy evidence link").press("Enter");
  const text = page.getByRole("textbox", { name: "Copy manually" });
  await expect(text).toBeFocused();
  await expect(text).toHaveValue(page.url());
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    320,
  );
  await resume.press("Enter");
  await expect(page).toHaveURL("/#" + next);
});

test("switching to a failed attempt clears the previous citation", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  const path = "/api/runs/" + id;
  const run = await (await request.get(path)).json();
  run.execution = "error";
  run.error = "Connection closed";
  run.attempts.push({ events: [], execution: "error" });
  run.grades[0].attempts.push({ checks: [], verdict: "inconclusive" });
  await page.route("**" + path, (r) => r.fulfill({ json: run }));
  await page.goto("/#" + id + "?grade=1&attempt=1&event=2");
  await button(page, "View error on attempt 2").click();
  await expect(page).toHaveURL("/#" + id + "?grade=1&attempt=2");
  await expect(page.getByRole("alert")).toContainText("Connection closed");
  await page.reload();
  await expect(page.getByLabel("Attempt", { exact: true })).toHaveValue("1");
});

async function openFromSearch(page: Page, id: string) {
  await page.getByLabel("Search workspace").fill(id);
  await button(page, "Search all runs").click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: new RegExp(id.slice(0, 8)) })
    .click();
  await expect(button(page, "Back to All runs")).toBeVisible();
}

test("Back through two investigations restores the correct search and row each time", async ({
  page,
  request,
}) => {
  const first = await launch(request),
    second = await launch(request);
  await page.goto("/");
  await openFromSearch(page, first);
  await openFromSearch(page, second);
  const dialog = page.getByRole("dialog");
  for (const id of [second, first]) {
    await page.goBack();
    await expect(dialog.getByRole("searchbox")).toHaveValue(id);
    await expect(
      dialog.getByRole("button", { name: new RegExp(id.slice(0, 8)) }),
    ).toBeFocused();
  }
});

test("declining to leave a generated draft preserves historical evidence and the return action", async ({
  page,
  request,
}) => {
  const id = await launch(request, "reschedule");
  await request.post("/api/runs/" + id + "/rejudge", { data: {} });
  await page.goto("/");
  await openFromSearch(page, id);
  await page.getByLabel("Grading version").selectOption("0");
  const url = page.url();
  await button(page, "Create test from failure").click();
  await button(page, "Create draft").click();
  const name = page.getByLabel("Name", { exact: true });
  await name.fill("Unsaved");
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.goBack();
  await expect(name).toHaveValue("Unsaved");
  await expect(page).toHaveURL(url);
  await page.keyboard.press("Escape");
  await button(page, "Discard changes").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByLabel("Grading version")).toHaveValue("0");
  await button(page, "Back to All runs").click();
  await expect(page.getByRole("dialog").getByRole("searchbox")).toHaveValue(id);
});

test("Back asks before discarding resource edits to restore All runs", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  await page.route("**/api/resources", (route) =>
    route.fulfill({
      json: {
        configured: true,
        resources: [],
        destinations: [
          {
            provider: "vapi",
            environment: "dev",
            kind: "assistants",
            directory: "assistants",
            formats: [".md"],
          },
        ],
      },
    }),
  );
  await page.goto("/");
  await openFromSearch(page, id);
  const url = page.url();
  const state = await page.evaluate(() => history.state);
  await button(page, "Workspaces").click();
  await button(page, "Resources").click();
  await button(page, "New resource").click();
  const resourceId = page.getByLabel("Resource ID", { exact: true });
  await resourceId.fill("desk");
  page.once("dialog", (prompt) => prompt.dismiss());
  await page.goBack();
  await expect(resourceId).toHaveValue("desk");
  await expect(button(page, "Preview changes")).toBeDisabled();
  await resourceId.clear();
  const editor = page.getByLabel("File contents");
  await editor.fill("Unsaved assistant");
  page.once("dialog", (prompt) => prompt.dismiss());
  await page.goBack();
  await expect(editor).toHaveValue("Unsaved assistant");
  await expect(page).toHaveURL(url);
  expect(await page.evaluate(() => history.state)).toEqual(state);
  page.once("dialog", (prompt) => prompt.accept());
  await page.goBack();
  await expect(editor).toHaveCount(0);
  await expect(page.getByRole("dialog").getByRole("searchbox")).toHaveValue(id);
});

test("Follow cannot interrupt report preparation", async ({
  page,
  request,
}) => {
  const id = await launch(request);
  const wait = Promise.withResolvers<void>();
  await page.route("**/report-preview", async (r) => {
    await wait.promise;
    await r.continue();
  });
  await page.goto("/#" + id);
  await page.getByLabel("Follow", { exact: true }).check();
  await button(page, "Preview report").click();
  try {
    const other = await launch(request);
    await expect(page.locator("nav")).toContainText(other.slice(0, 8));
    await expect(page).toHaveURL("/#" + id);
  } finally {
    wait.resolve();
  }
  await expect(page.getByRole("dialog")).toContainText("Preview only");
});

test("switching attempts keeps focus and hides previously revealed tool arguments", async ({
  page,
  request,
}) => {
  const before = await launch(request, "reschedule");
  await request.post("/api/runs/" + before + "/pin?grade=1", { data: {} });
  const after = await launch(request, "reschedule", "demo-fixed");
  for (const id of [before, after]) {
    const path = "/api/runs/" + id;
    const run = await (await request.get(path)).json();
    run.attempts.push(structuredClone(run.attempts[0]));
    run.grades[0].attempts.push(structuredClone(run.grades[0].attempts[0]));
    await page.route("**" + path, (r) => r.fulfill({ json: run }));
  }
  await page.route("**/compare?*", async (r) => {
    const data = await (await r.fetch()).json();
    data.checks.push(...data.checks.map((c: object) => ({ ...c, attempt: 2 })));
    await r.fulfill({ json: data });
  });
  await page.goto("/#" + after);
  await button(page, "Compare with pinned run").click();
  const comparison = page.getByRole("region", { name: "Baseline comparison" });
  await comparison
    .getByRole("button", { name: /Show changed arguments/ })
    .first()
    .press("Enter");
  await expect(comparison).toContainText("Thursday");
  const picker = page.getByLabel("Attempt", { exact: true });
  await picker.focus();
  await picker.selectOption("1");
  await expect(picker).toBeFocused();
  await expect(comparison).not.toContainText("Thursday");
  await expect(
    comparison.getByRole("button", { name: /Show changed arguments/ }).first(),
  ).toBeVisible();
});

test("an unknown run explains how to recover without changing workspaces", async ({
  page,
  request,
}) => {
  await launch(request);
  await page.addInitScript(() => (localStorage.home = "Follow runs"));
  await page.goto("/#" + "0".repeat(32) + "?grade=1&attempt=1");
  await expect(page.getByRole("alert")).toContainText(
    "unavailable in this workspace",
  );
  await button(page, "Open project").click();
  await expect(button(page, "Run test")).toBeVisible();
  await expect(page.getByLabel("Follow", { exact: true })).not.toBeChecked();
  await expect(page).toHaveURL("/");
});

test("returning to another grade cancels a pending failure draft", async ({
  page,
  request,
}) => {
  const id = await launch(request, "reschedule");
  const path = "/api/runs/" + id;
  await request.post(path + "/rejudge", { data: {} });
  const address = "/#" + id + "?grade=";
  await page.goto(address + "2&attempt=1");
  const grade = page.getByLabel("Grading version");
  await expect(grade).toHaveValue("1");
  await page.goto(address + "1&attempt=1");
  await expect(grade).toHaveValue("0");
  const pending = Promise.withResolvers<import("@playwright/test").Route>();
  await page.route("**/failure-draft", (r) => pending.resolve(r));
  await button(page, "Create test from failure").click();
  await button(page, "Create draft").click();
  const route = await pending.promise;
  await page.goBack();
  await expect(grade).toHaveValue("1");
  const finished = page.waitForEvent("requestfinished", (r) =>
    r.url().endsWith("/failure-draft"),
  );
  await route.continue();
  await finished;
  await page.evaluate(
    () =>
      new Promise<void>((done) =>
        requestAnimationFrame(() => requestAnimationFrame(() => done())),
      ),
  );
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(grade).toHaveValue("1");
});

test("an externally ended session keeps unsent text recoverable without trapping Follow", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", {
      data: { selection: "confirm", manual: true },
    })
  ).json();
  await page.goto("/#" + ids[0]);
  await page.getByLabel("Follow", { exact: true }).check();
  await page.getByLabel("Caller message").fill("Retain locally");
  await request.post("/api/runs/" + ids[0] + "/cancel", { data: {} });
  const next = await launch(request);
  await expect(button(page, "Resume Follow")).toBeDisabled();
  await expect(page.getByLabel("Unsent message", { exact: true })).toHaveValue(
    "Retain locally",
  );
  await button(page, "Discard unsent message").click();
  await button(page, "Resume Follow").click();
  await expect(page).toHaveURL("/#" + next);
});

test("a comparison ignores object key order and matches only unambiguous cited calls", async ({
  page,
  request,
}) => {
  const before = await launch(request, "reschedule");
  await request.post("/api/runs/" + before + "/pin?grade=1", { data: {} });
  const after = await launch(request, "reschedule", "demo-fixed");
  for (const id of [before, after]) {
    const path = "/api/runs/" + id;
    const run = await (await request.get(path)).json();
    const events = run.attempts[0].events;
    const call = events.find((e: { id: number }) => e.id === 4);
    const old = id === before;
    call.data = {
      slot: old
        ? { nested: { day: "Friday", time: "10" } }
        : { nested: { time: "10", day: "Friday" } },
      order: old ? [1, 2] : [2, 1],
    };
    events.unshift({
      ...call,
      id: 10,
      turn: 1,
      name: "lookup",
      data: { number: old ? 1 : 2 },
    });
    events.push({
      ...call,
      id: 11,
      turn: 1,
      name: "lookup",
      data: { number: old ? 3 : 4 },
    });
    run.grades[0].attempts[0].checks[1].evidence = old ? [10, 4, 11] : [4, 11];
    await page.route("**" + path, (r) => r.fulfill({ json: run }));
  }
  await page.goto("/#" + after);
  await button(page, "Compare with pinned run").click();
  const diff = page.getByRole("region", { name: "Baseline comparison" });
  await expect(
    diff.getByRole("link", { name: "Current event #11" }),
  ).toBeVisible();
  await expect(
    diff.getByRole("button", { name: /Show changed arguments · lookup/ }),
  ).toHaveCount(0);
  await diff
    .getByRole("button", { name: /Show changed arguments · reschedule/ })
    .click();
  await expect(diff).not.toContainText("slot");
  await expect(diff).toContainText("[1,2] → [2,1]");
});
