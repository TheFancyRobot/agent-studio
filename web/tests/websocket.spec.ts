import { test, expect } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test("verify a raw audio socket in " + theme, async ({ page, request }) => {
    const project = await (await request.get("/api/project")).json();
    test.skip(!project.targets.websocket, "Requires voice extra");
    expect(JSON.stringify(project)).not.toContain("local-fixture");
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    await page
      .getByRole("combobox", { name: "Target", exact: true })
      .selectOption("websocket");
    const setup = page.getByText("PCM16 · 16000 Hz · agent first");
    await expect(setup).toBeVisible();
    await page
      .getByRole("button", { name: "Run test", exact: true })
      .press("Enter");
    await expect(
      page.getByText("Welcome to the desk.", { exact: false }),
    ).toBeVisible({ timeout: 16000 });
    await expect(
      page.getByRole("button", { name: "Run again", exact: true }),
    ).toBeVisible({ timeout: 16000 });
    await expect(setup).toBeVisible();
    const id = new URL(page.url()).hash.slice(1);
    const run = await (await request.get("/api/runs/" + id)).json();
    expect(run.execution).toBe("completed");
    expect(run.attempts[0].greeting).toBe("Welcome to the desk.");
    expect(
      run.attempts[0].events
        .filter((e: { kind: string }) => e.kind === "agent")
        .map((e: { text: string }) => e.text),
    ).toEqual(["Thursday at 10 AM.", "Thursday at 10 AM."]);
    expect(JSON.stringify(run)).not.toMatch(
      /local-fixture|Ignore this|ws:\/\/|call_id/,
    );
    expect(
      await page.evaluate(() => document.body.scrollWidth <= innerWidth),
    ).toBe(true);
    await page.screenshot({ path: "test-results/socket-" + theme + ".png" });
  });
}
