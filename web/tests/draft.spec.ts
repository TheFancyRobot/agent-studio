import { test, expect, type Page } from "@playwright/test";

for (const theme of ["light", "dark"] as const)
  test(
    "turn a failure into a reviewed test in " + theme,
    async ({ page, request }) => {
      const read = async () => (await request.get("/api/project")).json();
      const project = await read();
      const btn = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const { ids } = await (
        await request.post("/api/runs", { data: { selection: "reschedule" } })
      ).json();
      const history = async () => (await request.get("/api/runs")).json();
      await page.emulateMedia({ colorScheme: theme });
      if (theme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      const total = (await history()).length;
      await page.goto("/#" + ids[0]);
      try {
        await btn("Create test from failure").press("Enter");
        const include = page.getByLabel("Include recorded caller text");
        await expect(include).not.toBeChecked();
        const dialog = page.getByRole("dialog");
        await dialog.screenshot({
          path: "test-results/draft-" + theme + ".png",
        });
        if (theme === "light") await include.press("Space");
        await btn("Create draft").press("Enter");
        await expect(page.getByLabel("Default target")).toHaveValue("demo");
        const first = page.getByLabel("Turn 1", { exact: true });
        await expect(first).toHaveValue(
          theme === "dark" ? "" : project.definition.scenarios[0].turns[0],
        );
        await expect(btn("Save changes")).toHaveCount(0);
        await expect(page.getByLabel("Check name")).toHaveCount(2);
        await page
          .getByLabel("Name", { exact: true })
          .fill("Verify Tuesday instead");
        await page.getByLabel("Scenario ID").fill("tuesday");
        await first.fill("Can we move my appointment?");
        await page
          .getByLabel("Turn 2", { exact: true })
          .fill("How about Tuesday?");
        expect(
          await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        await btn("Preview").press("Enter");
        await expect(dialog).toContainText("Verify Tuesday instead");
        expect((await read()).source).toBe(project.source);
        await btn("Save changes").press("Enter");
        await expect(dialog).toBeHidden();
        const saved = (await read()).definition.scenarios.at(-1);
        expect(saved.id).toBe("tuesday");
        expect(saved.turns).toEqual([
          "Can we move my appointment?",
          "How about Tuesday?",
        ]);
        expect(saved.checks).toHaveLength(2);
        expect((await history()).length).toBe(total);
      } finally {
        expect(
          (
            await request.put("/api/project", {
              data: {
                revision: (await read()).revision,
                source: project.source,
              },
            })
          ).ok(),
        ).toBeTruthy();
      }
    },
  );

test("Back dismisses a draft with private caller turns", async ({ page }) => {
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await page.goto("/");
  await btn("Run test").click();
  await btn("Create test from failure").click();
  await page.getByLabel("Include recorded caller text").check();
  await btn("Create draft").click();
  await expect(page.getByLabel("Turn 1", { exact: true })).not.toHaveValue("");
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.goForward();
  await expect(btn("Create test from failure")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

async function saveGeneratedDraft(page: Page) {
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await page.goto("/");
  await btn("Run test").click();
  await btn("Create test from failure").click();
  await page.getByLabel("Include recorded caller text").check();
  await btn("Create draft").click();
  const name = page.getByLabel("Name", { exact: true });
  await name.fill("First draft");
  await page.getByLabel("Scenario ID").fill("first");
  await btn("Preview").click();
  const pending = Promise.withResolvers<import("@playwright/test").Route>();
  await page.route("**/api/project", (route) =>
    route.request().method() === "PUT"
      ? pending.resolve(route)
      : route.continue(),
  );
  await btn("Save changes").click();
  return pending.promise;
}

test("Back keeps edits when a pending draft save later fails", async ({
  page,
}) => {
  const save = await saveGeneratedDraft(page);
  const url = page.url();
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.goBack();
  await save.fulfill({
    status: 422,
    json: { detail: "The file changed. Reload before saving." },
  });
  await expect(page).toHaveURL(url);
  await expect(page.getByRole("alert")).toContainText("The file changed");
  await page.getByRole("button", { name: "Back to edit" }).click();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue(
    "First draft",
  );
  await expect(page.getByLabel("Scenario ID")).toHaveValue("first");
});

test("a late save cannot replace another draft after Back and Forward", async ({
  page,
  request,
}) => {
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  const project = await (await request.get("/api/project")).json();
  const save = await saveGeneratedDraft(page);
  const name = page.getByLabel("Name", { exact: true });
  page.once("dialog", (dialog) => dialog.accept());
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.goForward();
  await btn("Create test from failure").click();
  await btn("Create draft").click();
  await name.fill("Second draft");
  const done = page.waitForEvent(
    "requestfinished",
    (r) => r.method() === "PUT",
  );
  await save.fulfill({ json: project });
  await done;
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(name).toHaveValue("Second draft", { timeout: 2000 });
});

test("Back asks before discarding edits to a generated draft", async ({
  page,
}) => {
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await page.goto("/");
  await btn("Run test").click();
  await btn("Create test from failure").click();
  await btn("Create draft").click();
  const name = page.getByLabel("Name", { exact: true });
  await name.fill("My unsaved draft");
  const url = page.url();
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.goBack();
  await expect(page).toHaveURL(url);
  await expect(name).toHaveValue("My unsaved draft");
  page.once("dialog", (dialog) => dialog.accept());
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(btn("Run test")).toBeVisible();
});
