import { test, expect } from "@playwright/test";

for (const theme of ["Dark", "Light"]) {
  test("manage a stored model key in " + theme, async ({ page, request }) => {
    if (theme === "Dark")
      await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    await button("Preferences").press("Enter");
    await button(theme).click();
    const key = page.getByLabel("New simulated caller API key");
    for (const op of ["Add key", "Replace key"]) {
      await button(op).press("Enter");
      await expect(key).toBeFocused();
      await expect(key).toHaveValue("");
      await expect(key).toHaveAttribute("type", "password");
      await key.fill("fictional-key-" + theme);
      await key.scrollIntoViewIfNeeded();
      const dialog = page.getByRole("dialog");
      expect(
        await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBe(true);
      await page.screenshot({ path: "test-results/key-" + theme + ".png" });
      await button("Save key").press("Enter");
      await expect(key).toHaveCount(0);
      await expect(page.getByText("Saved · Access not verified")).toBeVisible();
      expect(await (await request.get("/api/project")).text()).not.toContain(
        "fictional-key-",
      );
    }
    await button("Remove key").click();
    await button("Confirm removal").click();
    await expect(page.getByText("No key saved")).toBeVisible();
  });
}

test("retry a failed project refresh without repeating a key change", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Preferences" }).click();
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
  await page.route("**/api/project", (route) =>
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
    const retry = button("Refresh status");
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
