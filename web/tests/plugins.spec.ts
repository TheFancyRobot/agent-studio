import { test, expect } from "@playwright/test";

for (const theme of ["dark", "light"] as const) {
  test("inspect installed plugins in " + theme, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 360, height: 800 });
    let reads = 0;
    await page.route("**/api/plugins", (route) => {
      expect(route.request().method()).toBe("GET");
      reads++;
      return route.fulfill({
        json:
          reads === 1
            ? []
            : [
                {
                  status: "compatible",
                  manifest: {
                    id: "booking",
                    version: "1.2.3",
                    sdk_min: 1,
                    sdk_max: 1,
                    capabilities: ["target"],
                    settings: { token: "secret" },
                    dependencies: [],
                    access: ["credentials", "network"],
                  },
                },
                { status: "invalid", distribution: "broken-wheel" },
              ],
      });
    });
    await page.goto("/");
    await page.getByRole("button", { name: "Settings" }).press("Enter");
    await page.getByRole("button", { name: "Plugins", exact: true }).click();
    const section = page.getByRole("region", { name: "Backend plugins" });
    expect(reads).toBe(0);
    const button = section.getByRole("button", { name: "Check manifests" });
    await button.press("Enter");
    await expect(section.getByRole("status")).toContainText(
      "No manifests found",
    );
    await button.press("Enter");
    await section.getByText("booking · 1.2.3 · compatible").press("Enter");
    await expect(section.getByText(/Invalid manifest/)).toContainText(
      "broken-wheel",
    );
    await expect(
      section.getByText("python -m agent_studio.plugins <id>"),
    ).toBeVisible();
    await expect(section.getByText(/Compatible checks metadata/)).toBeVisible();
    const fields = section.getByText(/token \(secret\)/);
    await fields.scrollIntoViewIfNeeded();
    await expect(fields).toBeVisible();
    expect(
      await section.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
    await page.screenshot({ path: "test-results/plugin-" + theme + ".png" });
    expect(reads).toBe(2);
  });
}
