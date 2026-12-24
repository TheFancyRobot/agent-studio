import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page, request }) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  await expect
    .poll(
      async () =>
        (await (await request.get("/api/runs/" + ids[0])).json()).busy,
    )
    .toBe(false);
  await page.goto("/#" + ids[0]);
});

test("preview original counts without a publisher", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.getByRole("button", { name: "Preview report" }).press("Enter");
  const dialog = page.getByRole("dialog", { name: /Launch report/ });
  await expect(dialog).toContainText("Preview only");
  await expect(
    dialog.getByRole("group", { name: "Report text" }),
  ).toContainText('"passed": 1');
  await expect(
    dialog.getByRole("button", { name: "Publish report" }),
  ).toHaveCount(0);
  await page.screenshot({ path: "test-results/report-light.png" });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Preview report" }),
  ).toBeFocused();
});

for (const success of [true, false]) {
  test(
    "review plain text before delivery · " +
      (success ? "accepted" : "unconfirmed"),
    async ({ page }) => {
      await page.emulateMedia({ colorScheme: "dark" });
      await page.setViewportSize({ width: 360, height: 800 });
      const token = "a".repeat(32);
      const text = "<b>Decision pass</b>\n" + "x".repeat(120);
      const integration = { plugin: "sink", version: "1.0" };
      await page.route("**/report-preview", (route) =>
        route.fulfill({
          json: {
            text,
            reporter: { plugin: "custom", version: "1.0" },
            gate: {
              decision: "block",
              policy: "block",
              passed: 0,
              failed: 1,
              incomplete: 0,
              pending: 0,
            },
            integration,
            destination: success ? "Release review" : undefined,
            token,
            request_id: "e".repeat(64),
          },
        }),
      );
      const requests: unknown[] = [];
      const { promise, resolve } = Promise.withResolvers<void>();
      await page.route("**/publish-report", async (route) => {
        requests.push(route.request().postDataJSON());
        await promise;
        if (success)
          await route.fulfill({ json: { request_id: "e".repeat(64) } });
        else await route.abort();
      });
      const preview = page.getByRole("button", { name: "Preview report" });
      await preview.press("Enter");
      const dialog = page.getByRole("dialog", { name: /Launch report/ });
      const gate = dialog.getByRole("group", { name: "Studio merge gate" });
      await expect(gate).toContainText("Blocked");
      await expect(gate).toContainText("1 failed");
      await expect(dialog).toContainText("Reporter text · custom 1.0");
      await expect(
        dialog.getByRole("group", { name: "Report text" }),
      ).toHaveText(text);
      await expect(dialog.locator("b")).toHaveCount(0);
      await expect(dialog).toContainText("sink 1.0");
      await expect(dialog).toContainText(
        success ? "Release review" : "Destination unknown",
      );
      await expect(dialog).toContainText("Official decision");
      await expect(dialog).not.toContainText(token);
      expect(
        await dialog.evaluate((e) => e.scrollWidth <= e.clientWidth),
      ).toBeTruthy();
      await page.screenshot({ path: "test-results/report-dark.png" });
      await dialog.getByRole("button", { name: "Cancel" }).click();
      await expect(preview).toBeFocused();
      expect(requests).toHaveLength(0);
      await preview.press("Enter");
      await dialog
        .getByRole("button", { name: "Publish report" })
        .press("Enter");
      try {
        await expect(
          dialog.getByRole("button", { name: "Publishing…" }),
        ).toBeDisabled();
        await page.keyboard.press("Escape");
        await expect(dialog).toBeVisible();
      } finally {
        resolve();
      }
      await expect(
        dialog.getByRole(success ? "status" : "alert"),
      ).toContainText(success ? "accepted" : "Delivery unconfirmed");
      await expect(
        dialog.getByRole("button", { name: "Publish report" }),
      ).toHaveCount(0);
      expect(requests).toEqual([{ token }]);
    },
  );
}
