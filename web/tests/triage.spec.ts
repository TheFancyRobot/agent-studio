import { test, expect } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const)
  test(
    "keep triage drafts across concurrent decisions in " + colorScheme,
    async ({ page, request }) => {
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      const btn = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const section = page.getByRole("region", { name: "Run triage" });
      await page.goto("/");
      await btn("Run test").click();
      await expect(
        page.getByRole("heading", { name: "Book the requested day", level: 2 }),
      ).toBeVisible();
      const trigger = await btn("Add triage note").elementHandle();
      await btn("Add triage note").press("Enter");
      const owner = section.getByLabel("Owner (optional)");
      const note = section.getByLabel("Triage note");
      const status = section.getByRole("combobox", { name: "Disposition" });
      await expect(owner).toBeFocused();
      expect(await trigger.evaluate((el) => el.isConnected)).toBe(true);
      await section.getByRole("button", { name: "Cancel" }).press("Enter");
      await expect(btn("Add triage note")).toBeFocused();
      await page.keyboard.press("Enter");
      await page.keyboard.type("Booking team");
      await expect(owner).toBeFocused();
      await expect(owner).toHaveValue("Booking team");
      await note.fill("The tool saved Thursday instead of Friday.");
      await status.selectOption("confirmed");
      expect(
        await section.evaluate((e) => e.scrollWidth <= e.clientWidth),
      ).toBe(true);
      await section.screenshot({
        path: "test-results/triage-" + colorScheme + ".png",
      });
      const delayed = Promise.withResolvers<void>();
      await page.route(
        "**/triage",
        async (route) => {
          await delayed.promise;
          await route.continue();
        },
        { times: 1 },
      );
      await btn("Save note").press("Enter");
      try {
        await expect(owner).toBeDisabled();
        await expect(status).toBeDisabled();
        await expect(note).toBeDisabled();
      } finally {
        delayed.resolve();
      }
      await expect(section).toContainText("Booking team");
      await expect(btn("Add triage note")).toBeFocused();
      await section.getByText("Triage notes (1)").press("Enter");
      await expect(section).toContainText("saved Thursday");
      await btn("Add triage note").click();
      await note.fill("My pending note");
      const id = new URL(page.url()).hash.slice(1);
      const path = "/api/runs/" + id;
      const before = await (await request.get(path)).json();
      expect(
        (
          await request.post(path + "/triage", {
            data: {
              revision: 1,
              grade: 1,
              owner: "Desk QA",
              disposition: "investigating",
              note: "Recheck Friday",
            },
          })
        ).ok(),
      ).toBe(true);
      await expect(btn("Save note")).toBeDisabled();
      await expect(section).toContainText("Recheck Friday");
      await btn("Use latest values").click();
      await expect(owner).toBeFocused();
      await expect(owner).toHaveValue("Desk QA");
      await expect(status).toHaveValue("investigating");
      await expect(note).toHaveValue("My pending note");
      await status.selectOption("resolved");
      await btn("Save note").click();
      await expect(section.getByText("Triage notes (3)")).toBeVisible();
      const after = await (await request.get(path)).json();
      expect(after.grades).toEqual(before.grades);
      expect(after.triage.at(-1)).toMatchObject({
        client: "web",
        disposition: "resolved",
        note: "My pending note",
        owner: "Desk QA",
      });
      if (colorScheme === "dark") await btn("Toggle navigation").click();
      await page.getByLabel("Search workspace").fill("desk qa");
      await expect(
        page.getByRole("navigation").getByText("resolved · Desk QA").first(),
      ).toBeVisible();
    },
  );

test("review open triage in the optional inbox", async ({ page, request }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Run test").press("Enter");
  await button("Add triage note").press("Enter");
  await page.getByLabel("Owner (optional)").fill("Inbox QA");
  await page.getByLabel("Triage note").fill("Keep this note with the run.");
  await button("Save note").press("Enter");
  await expect(page.getByRole("region", { name: "Run triage" })).toContainText(
    "Inbox QA",
  );
  const id = new URL(page.url()).hash.slice(1);
  const count = async () =>
    (await (await request.get("/api/runs")).json()).length;
  const before = await count();
  await button("Toggle navigation").press("Enter");
  await button("Changes").press("Enter");
  await button("Review inbox").press("Enter");
  const inbox = page.getByRole("dialog", { name: "Review inbox" });
  await inbox
    .getByRole("searchbox", { name: "Search review inbox" })
    .fill("Inbox QA");
  await inbox
    .getByRole("button", { name: "Search", exact: true })
    .press("Enter");
  const row = inbox.locator('[data-run="' + id + '"]');
  await expect(row).toContainText("investigating · Inbox QA");
  await expect(row).not.toContainText("Keep this note");
  await row.press("Enter");
  await button("Back to Review inbox").press("Enter");
  await expect(row).toBeFocused();
  await row.press("Enter");
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/runs?*inbox=true*", async (route) => {
    const response = await route.fetch();
    await held;
    await route.fulfill({ response });
  });
  try {
    await button("Back to Review inbox").press("Enter");
    await inbox.getByRole("searchbox").focus();
    await page.keyboard.press("Tab");
    const search = inbox.getByRole("button", { name: "Search", exact: true });
    await expect(search).toBeFocused();
    release();
    await expect(row).toBeVisible();
    await expect(search).toBeFocused();
  } finally {
    release();
  }

  expect(await count()).toBe(before);
});
