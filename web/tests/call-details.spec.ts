import { test, expect } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test("inspect a late Vapi result in " + theme, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 390, height: 844 });
    const { ids } = await (
      await request.post("/api/runs", { data: { selection: "confirm" } })
    ).json();
    const url = "/api/runs/" + ids[0];
    await expect
      .poll(async () => (await (await request.get(url)).json()).busy)
      .toBeFalsy();
    const run = await (await request.get(url)).json();
    run.target = "vapi-squad-voice.qa";
    run.mode = "audio";
    run.tool_policy = "external";
    run.attempts[0].call_id = "fixture-call";
    await page.route("**" + url, (route) => route.fulfill({ json: run }));
    await page.route("**" + url + "/attempts/1/refresh-call", (route) => {
      expect(route.request().method()).toBe("POST");
      const data = {
        status: "ended",
        end_reason: "customer-ended-call",
        checked: "2026-12-20T01:00:00Z",
        cost_usd: 0.0037,
        assistant_sequence: [1, 2, 1],
      };
      run.attempts[0].vapi = data;
      return route.fulfill({ json: data });
    });
    await page.goto("/#" + ids[0]);
    await page
      .getByRole("button", { name: "Refresh call details" })
      .press("Enter");
    const detail = page.getByRole("region", { name: "Vapi call details" });
    await expect(detail).toContainText("USD 0.0037");
    await expect(detail).toContainText(
      "Assistant 1 → Assistant 2 → Assistant 1",
    );
    await expect(detail).toContainText("customer-ended-call");
    await detail.scrollIntoViewIfNeeded();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
    await page.screenshot({
      path: "test-results/call-details-" + theme + ".png",
    });
  });
}
