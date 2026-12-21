import { expect, test } from "@playwright/test";

for (const theme of ["Dark", "Light"]) {
  test("manage a provider account in " + theme, async ({ page }) => {
    if (theme === "Dark")
      await page.setViewportSize({ width: 390, height: 844 });
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const entries: object[] = [];
    let calls = 0;
    await page.route("**/api/project", async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: { ...(await response.json()), accounts: entries },
      });
    });
    await page.route("**/api/accounts**", async (route) => {
      const data = route.request().postDataJSON();
      if (route.request().url().endsWith("/remove")) {
        expect(data).toEqual({ provider: "vapi", name: "qa", revision: "2" });
        entries.pop();
        await route.fulfill({ json: { removed: true } });
        return;
      }
      expect(data).toEqual({
        provider: "vapi",
        name: "qa",
        revision: calls ? "1" : "",
        voice: false,
        key: "fictional-key",
        org_id: "example-org",
        assistant_id: "example-id",
        squad_id: "",
      });
      entries[0] = {
        provider: "vapi",
        name: "qa",
        revision: String(++calls),
        checked: "2026-01-01T00:00:00Z",
        targets: ["vapi.qa", "vapi-squad.qa"],
        voice: false,
        overridden: false,
      };
      await route.fulfill({ json: entries[0] });
    });
    await page.goto("/");
    await button("Settings").click();
    await button("Preferences").click();
    await button(theme).click();
    await button("Integrations").click();
    await button("Add account").press("Enter");
    await expect(
      page.getByRole("combobox", { name: "Provider", exact: true }),
    ).toBeFocused();
    await page.getByLabel("Profile name").fill("qa");
    for (const step of ["create", "replace"]) {
      if (step === "replace") await button("Replace").click();
      const key = page.getByLabel("Private API key");
      await expect(key).toHaveAttribute("type", "password");
      await expect(key).toHaveValue("");
      await key.fill("fictional-key");
      await page.getByLabel("Organization ID").fill("example-org");
      await page.getByLabel("Assistant ID").fill("example-id");
      if (step === "create") {
        await page.screenshot({
          path: "test-results/accounts-" + theme + ".png",
        });
        expect(
          await page
            .getByRole("dialog")
            .evaluate((e) => e.scrollWidth <= e.clientWidth),
        ).toBeTruthy();
      }
      await button("Verify and save").click();
      await expect(button("Replace")).toBeVisible();
      await expect(key).toHaveCount(0);
      expect(
        await page.evaluate(() => JSON.stringify(localStorage)),
      ).not.toContain("fictional-key");
    }
    await button("Remove").click();
    await expect(button("Cancel")).toBeFocused();
    await button("Cancel").press("Enter");
    await button("Remove").click();
    await button("Remove account").press("Enter");
    await expect(
      page.getByText("Account removed from this workspace."),
    ).toBeVisible();
    await expect(button("Replace")).toHaveCount(0);
  });
}
