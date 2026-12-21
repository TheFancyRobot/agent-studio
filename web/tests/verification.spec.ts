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

for (const theme of ["light", "dark"] as const) {
  test("review launch regressions in " + theme, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 360, height: 800 });
    async function launch(target: string) {
      const { ids } = await (
        await request.post("/api/runs", {
          data: { selection: "booking", target },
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
      return ids;
    }
    const before = await launch("demo-fixed");
    const after = await launch("demo");
    await request.post("/api/runs/" + before[0] + "/rejudge", { data: {} });
    await expect
      .poll(
        async () =>
          (await (await request.get("/api/runs/" + before[0])).json()).grades
            .length,
      )
      .toBe(2);
    const selection = theme === "dark" ? "b".repeat(80) : "booking";
    await page.route("**/api/runs/" + after[1], async (route) => {
      const response = await route.fetch();
      const run = await response.json();
      run.launch.selection = selection;
      await route.fulfill({ response, json: run });
    });
    await page.goto("/#" + after[1]);
    await page.getByRole("button", { name: "Compare launches" }).press("Enter");
    const dialog = page.getByRole("dialog", {
      name: "Compare launches · " + selection,
    });
    await expect(dialog.getByText("regressed", { exact: true })).toBeVisible();
    await expect(dialog.getByRole("status")).toContainText(
      "1 regressed · 0 recovered · 2 total",
    );
    await expect(dialog.getByText("unchanged", { exact: true })).toBeVisible();
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
    await page.screenshot({
      path: "test-results/regressions-" + theme + ".png",
    });
    const input = dialog.getByLabel(/Baseline run ID/);
    await input.fill(after[0]);
    await input.press("Enter");
    await expect(dialog.getByRole("alert")).toContainText("different launch");
    await expect(dialog.getByText("regressed", { exact: true })).toHaveCount(0);
    await input.fill(before[1]);
    await input.press("Enter");
    await dialog
      .getByRole("button", {
        name: "Baseline for reschedule, demo-fixed, passed",
      })
      .press("Enter");
    await expect(page).toHaveURL(new RegExp("#" + before[0] + "$"));
    await expect(dialog).toHaveCount(0);
    await expect(page.getByLabel("Grading version")).toHaveValue("0");
  });
}
