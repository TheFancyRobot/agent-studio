import { test, expect } from "@playwright/test";

test("navigate a full library and return from a cited event after 50 caller turns", async ({
  page,
  request,
}) => {
  test.setTimeout(60000);
  const read = async () => (await request.get("/api/project")).json();
  const original = await read();
  const definition = original.definition;
  definition.scenarios = Array.from({ length: 100 }, (_, i) => ({
    id: "case-" + (i + 1),
    name: "Booking case " + (i + 1),
    target: "demo",
    turns:
      i === 99
        ? Array.from({ length: 50 }, (_, j) =>
            j === 0
              ? "When?\n" + "x".repeat(7800)
              : "When is my next appointment?",
          )
        : ["When?"],
    checks: [
      { name: "Final reply", kind: "contains", expect: "Thursday", turn: 50 },
    ],
  }));
  definition.suites = {};
  const saved = await request.put("/api/project", {
    data: { revision: original.revision, definition },
  });
  expect(saved.ok()).toBeTruthy();
  try {
    await page.goto("/");
    const nav = page.getByRole("navigation");
    await expect(nav.getByRole("button", { name: /Booking case/ })).toHaveCount(
      100,
    );
    await page.getByLabel("Search workspace").fill("case-100");
    await expect(nav.getByRole("button", { name: /Booking case/ })).toHaveCount(
      1,
    );
    await nav.getByRole("button", { name: "Booking case 100" }).press("Enter");
    await page
      .getByRole("button", { name: "Run test", exact: true })
      .press("Enter");
    const check = page.getByRole("button", {
      name: /Final reply.*Evidence #100/,
    });
    await expect(check).toBeVisible({ timeout: 42000 });
    await expect(page.getByRole("article")).toHaveCount(100);
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      await check.press("Enter");
      const event = page.getByRole("article", {
        name: "Evidence event 100",
        exact: true,
      });
      await expect(event).toBeFocused();
      await expect(event).toBeInViewport();
      await expect(event).toContainText("Thursday");
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      await page.keyboard.press("Tab");
      await expect(
        event.getByRole("button", { name: "Back to check" }),
      ).toBeFocused();
      await event.screenshot({
        path: "test-results/jump-" + colorScheme + ".png",
      });
      await page.keyboard.press("Enter");
      await expect(check).toBeFocused();
      await expect(check).toBeInViewport();
    }
  } finally {
    expect(
      (
        await request.put("/api/project", {
          data: { revision: (await read()).revision, source: original.source },
        })
      ).ok(),
    ).toBe(true);
  }
});

test("retry read failures without repeating a launch or clearing action errors", async ({
  page,
}) => {
  let offline = true,
    launches = 0;
  await page.route("**/api/project", (route) =>
    offline ? route.abort() : route.continue(),
  );
  await page.route("**/api/runs", (route) => {
    if (route.request().method() === "POST") {
      launches++;
      return route.fulfill({
        status: 422,
        json: { detail: "Project changed before launch" },
      });
    }
    return route.continue();
  });
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText(
    "Could not open workspace",
  );
  offline = false;
  const launch = page.getByRole("button", { name: "Run test", exact: true });
  await expect(launch).toBeVisible({ timeout: 8000 });
  await launch.press("Enter");
  const failure = page
    .getByRole("alert")
    .filter({ hasText: "Project changed before launch" });
  await expect(failure).toBeVisible();
  offline = true;
  const retry = page.getByRole("status").filter({ hasText: "Refresh failed" });
  await expect(retry).toBeVisible();
  await expect(failure).toBeVisible();
  offline = false;
  await expect(retry).toHaveCount(0, { timeout: 8000 });
  await expect(failure).toBeVisible();
  expect(launches).toBe(1);
});
