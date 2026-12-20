import { test, expect } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test("review a suite gate in " + theme, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 360, height: 800 });
    const { ids } = await (
      await request.post("/api/runs", {
        data: {
          selection: "booking",
          change: "https://github.com/example/booking/pull/17",
        },
      })
    ).json();
    await expect
      .poll(
        async () =>
          (
            await (
              await request.get("/api/runs/" + ids[0] + "/verification")
            ).json()
          ).pending,
      )
      .toBe(0);
    await page.goto("/#" + ids[1]);
    const link = page.getByRole("link", { name: /Open on GitHub/ });
    await expect(link).toHaveAttribute(
      "href",
      "https://github.com/example/booking/pull/17",
    );
    await expect(link).toHaveAttribute("rel", "noopener noreferrer");
    const gate = page.getByRole("region", { name: "Launch verification" });
    await gate.getByRole("button", { name: "Check merge gate" }).press("Enter");
    await expect(gate).toContainText("Launch · booking");
    await expect(gate).toContainText("Blocked");
    await expect(gate).toContainText(
      "1 passed · 1 failed · 0 incomplete · 0 pending",
    );
    await gate.scrollIntoViewIfNeeded();
    expect(await gate.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
      true,
    );
    await page.screenshot({ path: "test-results/gate-" + theme + ".png" });
  });
}
