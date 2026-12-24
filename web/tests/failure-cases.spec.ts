import { expect, test } from "@playwright/test";

test("stage failures with fictional values and open private source evidence", async ({
  page,
  request,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  const ids = [];
  for (const _ of [0, 1]) {
    const run = await request.post("/api/runs", {
      data: { selection: "reschedule", target: "demo" },
    });
    expect(run.ok()).toBe(true);
    ids.push((await run.json()).ids[0] as string);
  }
  const dialog = page.getByRole("dialog", { name: "Datasets and test plans" });
  for (const id of ids) {
    if (!page.url().startsWith("http")) await page.goto("/#" + id);
    else
      await page.evaluate((run) => {
        location.hash = run;
      }, id);
    await page
      .getByRole("button", { name: "Create test from failure" })
      .click();
    await page.getByRole("button", { name: "Stage dataset case" }).click();
    await expect(dialog.getByLabel("Destination dataset")).toBeVisible();
    if (id === ids[0])
      await dialog.getByRole("button", { name: "Close" }).press("Enter");
  }
  const input = dialog.getByLabel("Fictional caller input");
  const expected = dialog.getByLabel("Fictional expected value");
  for (let i = 0; i < 2; i++) {
    await input.nth(i).fill("Fictional booking request");
    await expected.nth(i).fill("Friday");
  }
  await dialog.getByLabel("Destination dataset").fill("curated-bookings");
  const preview = dialog.getByRole("button", { name: "Preview curated cases" });
  await preview.press("Enter");
  await expect(dialog.getByRole("alert")).toContainText(
    "Case 2 · This intent and expectation already exist.",
  );
  await input.nth(1).fill("Move a fictional appointment");
  await preview.press("Enter");
  await expect(
    dialog.getByRole("region", { name: "Curation preview" }),
  ).toContainText("2 added · 0 unchanged");
  const count = (await (await request.get("/api/runs")).json()).length;
  await dialog
    .getByRole("button", { name: "Save curated revision" })
    .press("Enter");
  await expect(dialog.getByRole("status")).toContainText(
    "Saved 2 cases to curated-bookings.",
  );
  expect((await (await request.get("/api/runs")).json()).length).toBe(count);
  await expect(dialog).toHaveJSProperty(
    "scrollWidth",
    await dialog.evaluate((element) => element.clientWidth),
  );
  await dialog
    .getByRole("button", { name: "Datasets", exact: true })
    .press("Enter");
  await dialog.getByLabel("Saved dataset").selectOption("curated-bookings");
  await dialog.getByText("Private source evidence").press("Enter");
  await dialog
    .getByRole("button", { name: new RegExp(ids[1].slice(0, 8)) })
    .press("Enter");
  await expect(page).toHaveURL(new RegExp(ids[1] + "\\?grade=1&attempt=1"));
});

test("a delayed curation save preserves failures staged after closing the dialog", async ({
  page,
  request,
}) => {
  const ids: string[] = [];
  for (const _ of [0, 1]) {
    const run = await request.post("/api/runs", {
      data: { selection: "reschedule", target: "demo" },
    });
    await expect(run).toBeOK();
    ids.push((await run.json()).ids[0]);
  }
  const panel = page.getByRole("dialog", { name: "Datasets and test plans" });
  async function stage() {
    await page
      .getByRole("button", { name: "Create test from failure" })
      .click();
    await page.getByRole("button", { name: "Stage dataset case" }).click();
  }
  let release!: () => void;
  const paused = new Promise<void>((resolve) => {
    release = resolve;
  });
  let accepted = false;
  await page.route("**/api/datasets/late-curation/curation", async (route) => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    accepted = true;
    await paused;
    await route.fulfill({ response });
  });
  try {
    await page.goto("/#" + ids[0]);
    await stage();
    await panel
      .getByLabel("Fictional caller input")
      .fill("Move a fictional booking.");
    await panel.getByLabel("Fictional expected value").fill("Friday");
    await panel.getByLabel("Destination dataset").fill("late-curation");
    await panel.getByRole("button", { name: "Preview curated cases" }).click();
    await panel.getByRole("button", { name: "Save curated revision" }).click();
    await expect.poll(() => accepted).toBe(true);
    await panel.getByRole("button", { name: "Close" }).click();
    await page.evaluate((id) => {
      location.hash = id;
    }, ids[1]);
    await expect(page).toHaveURL(new RegExp(ids[1] + "$"));
    await stage();
    await expect(panel.getByLabel("Case ID")).toHaveCount(2);
    release();
    await expect(panel.getByLabel("Case ID")).toHaveCount(1);
    await expect(panel.getByLabel("Case ID")).toHaveValue(
      "failure-" + ids[1].slice(0, 8) + "-1-1",
    );
  } finally {
    release();
  }
});
