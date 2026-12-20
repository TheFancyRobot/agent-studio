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
