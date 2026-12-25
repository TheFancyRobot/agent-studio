import { test, expect } from "@playwright/test";

test.use({ storageState: { cookies: [], origins: [] } });

test("run actions stay closed until needed and remember the choice", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "reschedule" } })
  ).json();
  await page.goto("/#" + ids[0]);
  const actions = page.locator("summary", { hasText: "Triage, reports" });
  const pin = page.getByRole("button", { name: "Pin this run", exact: true });
  // Failed checks lead the list and keep their evidence links.
  const checks = page.locator("aside.inspector button.cardline");
  await expect(checks.first()).toContainText(/fail/i);
  await checks.first().press("Enter");
  await expect(page.locator("article .match").first()).toBeVisible();
  await expect(pin).toBeHidden();
  await actions.press("Enter");
  await expect(pin).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => localStorage.runActions))
    .toBe("true");
  await page.reload();
  await expect(pin).toBeVisible();
});

test("a collapsed section reports an unsaved triage note", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  await page.goto("/#" + ids[0]);
  const actions = page.locator("summary", { hasText: "Triage, reports" });
  await actions.press("Enter");
  // Leave the new form immediately, before Owner can take focus.
  await page
    .getByRole("button", { name: "Add triage note" })
    .evaluate(async (button: HTMLButtonElement) => {
      button.click();
      button.closest("details")!.querySelector("summary")!.focus();
      for (let i = 0; i < 3; i++)
        await new Promise<number>(requestAnimationFrame);
    });
  await expect(actions).toBeFocused();
  await page.getByLabel("Triage note", { exact: true }).fill("Check the day.");
  await actions.press("Enter");
  await expect(actions).toContainText("Unsaved triage note");
  await actions.press("Enter");
  await expect(page.getByLabel("Triage note", { exact: true })).toHaveValue(
    "Check the day.",
  );
});

test("restoring a comparison keeps the section's saved choice", async ({
  page,
  request,
}) => {
  await request.post("/api/runs", { data: { selection: "reschedule" } });
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "reschedule" } })
  ).json();
  await page.goto("/#" + ids[0]);
  await expect(
    page.getByRole("button", { name: "Set up rerun" }),
  ).toBeVisible();
  const stored = () => page.evaluate(() => localStorage.runActions);
  const actions = page.locator("summary", { hasText: "Triage, reports" });
  await actions.press("Enter");
  await page.getByRole("button", { name: "Compare launches" }).click();
  const dialog = page.getByRole("dialog", { name: /Compare launches/ });
  await dialog
    .getByRole("button", { name: /^Current for/ })
    .first()
    .click();
  await expect(dialog).toHaveCount(0);
  await actions.press("Enter");
  await expect.poll(stored).toBe("false");
  await page.goBack();
  await expect(dialog).toBeVisible();
  // Toggle events arrive after the section opens.
  await page.waitForTimeout(200);
  expect(await stored()).toBe("false");
  await page.keyboard.press("Escape");
  const nav = page.getByRole("navigation");
  await nav
    .getByRole("button", { name: "Confirm an existing booking", exact: true })
    .click();
  await expect(actions).toHaveCount(0);
  await page.locator(".run-row").first().click();
  await expect(actions).toBeVisible();
  await page.waitForTimeout(200);
  expect(await stored()).toBe("false");
});

test("the sidebar lists ten runs and opens the rest on request", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const [first] = await (await request.get("/api/runs")).json();
  await page.route("**/api/runs", (r) =>
    r.fulfill({
      json: Array.from({ length: 15 }, (_, i) => ({
        ...first,
        busy: false,
        id: i === 14 ? ids[0] : i.toString(16).padStart(32, "a"),
      })),
    }),
  );
  await page.goto("/#" + ids[0]);
  const rows = page.locator(".run-row");
  // The selected run stays visible even when it is older than the first ten.
  await expect(rows).toHaveCount(11);
  await expect(rows.last()).toHaveAttribute("aria-current", "page");
  const all = page
    .getByRole("navigation")
    .getByRole("button", { name: "All runs" });
  await all.press("Enter");
  await expect(page.getByRole("dialog", { name: "All runs" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(all).toBeFocused();
  await page.getByLabel("Search workspace").fill(first.name);
  await expect(rows).toHaveCount(15);
});

test("setting up a rerun starts nothing", async ({ page, request }) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  await page.goto("/#" + ids[0]);
  const count = async () =>
    (await (await request.get("/api/runs")).json()).length;
  const before = await count();
  await page.getByRole("button", { name: "Set up rerun" }).click();
  await expect(page.getByRole("button", { name: "Run test" })).toBeVisible();
  expect(await count()).toBe(before);
});

test("saving opens a collapsed check that needs a correction", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const names = dialog.getByLabel("Check name", { exact: true });
  const summary = dialog.locator("summary").first();
  await expect(names.first()).toBeHidden();
  await expect(dialog.getByLabel("Attempts", { exact: true })).toBeHidden();
  await summary.press("Enter");
  await names.first().fill("");
  await summary.press("Enter");
  await expect(names.first()).toBeHidden();
  const save = dialog.getByRole("button", { name: "Save changes" });
  await save.click();
  await expect(names.first()).toBeVisible();
  const corrections = dialog.getByRole("group", {
    name: "Correct these fields",
  });
  const heading = corrections.getByRole("heading");
  await expect(heading).toBeFocused();
  const first = corrections.getByRole("button").first();
  await page.keyboard.press("Tab");
  await expect(first).toBeFocused();
  // Save before the browser delivers the disclosure's queued toggle event.
  await save.evaluate((button: HTMLButtonElement) => {
    button.closest("dialog")!.querySelector("details")!.open = false;
    button.focus();
    button.click();
  });
  await expect(heading).toBeFocused();
  await expect(names.first()).toBeVisible();
  await summary.press("Enter");
  await expect(names.first()).toBeHidden();
  await first.press("Enter");
  await expect(names.first()).toBeFocused();
});

test("phone controls are at least 44 pixels tall", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Edit", exact: true }).waitFor();
  const small = await page
    .locator(".btn, .input, .select, .seg button, button.linkbtn, summary")
    .evaluateAll((all) =>
      all
        .filter((el) => el.checkVisibility() && el.clientHeight > 0)
        .filter((el) => el.getBoundingClientRect().height < 44)
        .map((el) => el.textContent),
    );
  expect(small).toEqual([]);
});

test("a missing key is explained once, in its role", async ({ page }) => {
  await page.route("**/api/project", async (route) => {
    const project = await (await route.fetch()).json();
    project.settings_issues.push("Judge has an unrelated problem.");
    await route.fulfill({ json: project });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  const role = page
    .getByRole("dialog")
    .locator("div")
    .filter({ has: page.getByText("Simulated caller", { exact: true }) })
    .filter({ has: page.getByRole("button", { name: "Add key" }) })
    .last();
  await expect(role.getByText("No key saved")).toHaveCount(1);
  const warnings = page.getByRole("status", { name: "Configuration warnings" });
  await expect(warnings).toContainText("unrelated problem");
  await expect(warnings).not.toContainText("needs an API key");
  await page.getByRole("button", { name: "Security", exact: true }).click();
  await expect(warnings).toContainText("needs an API key");
});
