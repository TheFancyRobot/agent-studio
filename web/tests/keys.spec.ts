import { test, expect } from "@playwright/test";

for (const theme of ["Dark", "Light"]) {
  test("manage a stored model key in " + theme, async ({ page, request }) => {
    if (theme === "Dark")
      await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    await button("Settings").press("Enter");
    await button("Preferences").click();
    await button(theme).click();
    await button("Integrations").click();
    for (const title of [
      "Simulated caller inference key",
      "Caller voice · aura",
    ]) {
      const section = page.getByRole("region", {
        name: title,
      });
      const key = section.getByLabel(/New .*API key/);
      for (const op of ["Add key", "Replace key"]) {
        await section.getByRole("button", { name: op }).press("Enter");
        await expect(key).toBeFocused();
        await expect(key).toHaveValue("");
        await expect(key).toHaveAttribute("type", "password");
        await key.fill("fictional-key-" + theme);
        await key.scrollIntoViewIfNeeded();
        const dialog = page.getByRole("dialog");
        expect(
          await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        await page.screenshot({
          path: "test-results/key-" + title + theme + ".png",
        });
        await button("Save key").press("Enter");
        await expect(key).toHaveCount(0);
        await expect(
          section.getByText("Saved · Access not verified"),
        ).toBeVisible();
        expect(await (await request.get("/api/project")).text()).not.toContain(
          "fictional-key-",
        );
      }
      await button("Remove key").click();
      await button("Confirm removal").click();
      await expect(section.getByText("No key saved")).toBeVisible();
    }
  });
}

test("a missing caller key blocks launch before connecting", async ({
  page,
  request,
}) => {
  test.skip(
    !(await (await request.get("/api/project")).json()).targets.websocket,
    "Requires voice extra",
  );
  await page.goto("/");
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption("websocket");
  const voice = page.getByRole("combobox", {
    name: "Caller voice",
    exact: true,
  });
  await page.setViewportSize({ width: 375, height: 740 });
  await voice.selectOption("aura");
  const run = page.getByRole("button", { name: "Run test", exact: true });
  await expect(run).toBeDisabled();
  await expect(
    page.getByText("Caller voice · aura needs a key."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Add key in Settings" }).click();
  await expect(page.getByLabel("New API key for aura")).toBeFocused();
  await expect(page.getByLabel("New API key for aura")).toBeInViewport();
  await page.getByRole("button", { name: "Back to workspace" }).click();
  await expect(voice).toHaveValue("aura");
  await expect(
    page.getByRole("combobox", { name: "Target", exact: true }),
  ).toHaveValue("websocket");
  await voice.selectOption("default");
  await expect(run).toBeEnabled();
});

test("retry a failed project refresh without repeating a key change", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Settings" }).click();
  const section = page.getByRole("region", {
    name: "Simulated caller inference key",
  });
  const button = (name: string) =>
    section.getByRole("button", { name, exact: true });
  await button("Add key").click();
  let writes = 0;
  let offline = false;
  await page.route("**/api/inference-keys**", async (route) => {
    writes++;
    if (writes === 1)
      return route.fulfill({
        status: 422,
        json: { detail: "Rejected fixture" },
      });
    offline = true;
    return route.continue();
  });
  await page.route(/\/api\/project(\?settings=true)?$/, (route) =>
    offline ? route.abort() : route.continue(),
  );
  const key = section.getByLabel("New simulated caller API key");
  await key.fill("example");
  await button("Save key").click();
  await expect(section.getByRole("alert")).toContainText("Rejected fixture");
  await expect(key).toHaveValue("example");
  for (const [action, next, count] of [
    ["Save key", "Remove key", 2],
    ["Confirm removal", "Add key", 3],
  ] as const) {
    await button(action).click();
    const retry = page.getByRole("button", { name: "Refresh status" });
    await expect(retry).toBeEnabled({ timeout: 2500 });
    await expect(key).toHaveCount(0);
    await expect(button(action)).toHaveCount(0);
    offline = false;
    await retry.press("Enter");
    await expect(button(next)).toBeVisible();
    expect(writes).toBe(count);
    if (next === "Remove key") await button(next).click();
  }
});
