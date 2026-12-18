import { test, expect } from "@playwright/test";
test("review a failure, verify the fix and compare it", async ({ page }) => {
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await expect(button("Run test")).toBeEnabled();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: "test-results/setup.png" });
  await button("Run test").click();
  await expect(
    page.getByText("Expected day = Friday. Received Thursday.").first(),
  ).toBeVisible();
  await page.getByRole("button", { name: /Book the requested day/ }).click();
  await expect(page.locator("#event-4 .match")).toBeVisible();
  await button("Pin this run").click();
  await expect(page.getByText("This run is pinned.")).toBeVisible();
  await button("Preferences").click();
  await button("Dark").click();
  await page.keyboard.press("Escape");
  await page.screenshot({ path: "test-results/review.png" });
  await button("Run again").click();
  await page
    .getByRole("combobox", { name: "Target" })
    .selectOption("demo-fixed");
  await button("Run test").click();
  await button("Compare with pinned run").click();
  await expect(page.getByText("fail → pass", { exact: true })).toBeVisible();
  await button("Rejudge").click();
  await expect(page.getByLabel("Grading version")).toBeVisible();
});
test("mobile interactive caller and editor", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await btn("Edit").click();
  await page
    .getByLabel("Turn 1", { exact: true })
    .fill("Can I move this appointment?");
  await btn("Save changes").click();
  await expect(page.getByText("Can I move this appointment?")).toBeVisible();
  await page.screenshot({ path: "test-results/mobile.png", fullPage: true });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await btn("Interactive").click();
  await btn("Start session").click();
  await page.getByLabel("Caller message").fill("Please move my appointment");
  await btn("Send").click();
  await expect(page.getByText(/Of course/)).toBeVisible();
  await btn("End").click();
  await expect(btn("Run again")).toBeVisible();
  await btn("Toggle navigation").click();
  await expect(page.getByLabel("Search workspace")).toBeVisible();
});
test("observe an external session", async ({ page, request }) => {
  await page.goto("/");
  await page.getByLabel("Follow", { exact: true }).check();
  const launch = await request.post("/api/runs", {
    data: { selection: "confirm", manual: true },
  });
  const { ids } = await launch.json();
  await expect(page).toHaveURL(new RegExp(ids[0]));
  await expect(page.getByLabel("Caller message")).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(page.getByText("cancelled", { exact: true })).toBeVisible();
});

for (const scheme of ["dark", "light"] as const)
  test("contrast and keyboard access in " + scheme, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Run test" })).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("link", { name: "Documentation" }),
    ).toBeFocused();
    const ratios = await page.evaluate(() => {
      function lum(rgb: string) {
        const [r, g, b] = rgb
          .match(/[0-9.]+/g)!
          .slice(0, 3)
          .map((v) => Number(v) / 255)
          .map((v) =>
            v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
          );
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      }
      return [
        "body",
        ".kicker",
        ".muted",
        ".btn-ghost",
        ".btn-primary",
        ".seg button",
        ".input",
        ".select",
        ".caller",
      ].map((s) => {
        const el = document.querySelector(s)!;
        const style = getComputedStyle(el);
        let ancestor: Element | null = el;
        while (
          ancestor &&
          getComputedStyle(ancestor).backgroundColor === "rgba(0, 0, 0, 0)"
        )
          ancestor = ancestor.parentElement;
        // Resolve color-mix results in the browser's sRGB canvas.
        const ctx = document.createElement("canvas").getContext("2d")!;
        ctx.fillStyle = getComputedStyle(
          ancestor ?? document.body,
        ).backgroundColor;
        ctx.fillRect(0, 0, 1, 1);
        const bg = Array.from(
          ctx.getImageData(0, 0, 1, 1).data.slice(0, 3),
        ).join(",");
        const [a, b] = [lum(style.color), lum(bg)].sort((a, b) => a - b);
        return { s, ratio: (b + 0.05) / (a + 0.05) };
      });
    });
    for (const { s, ratio } of ratios)
      expect(ratio, s).toBeGreaterThanOrEqual(4.5);
  });

import { execFile } from "node:child_process";
import { promisify } from "node:util";
test("MCP, REST, browser and CLI share the same evidence", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByLabel("Follow", { exact: true }).check();
  const { stdout } = await promisify(execFile)("../.venv/bin/python", [
    "tests/mcp_run.py",
  ]);
  const evidence = JSON.parse(stdout);
  expect(await (await request.get("/api/runs/" + evidence.id)).json()).toEqual(
    evidence,
  );
  await expect(page).toHaveURL(new RegExp(evidence.id));
  await expect(page.locator("#event-4")).toContainText("Thursday");
  await expect(
    page.getByText("Expected day = Friday. Received Thursday.").first(),
  ).toBeVisible();
});

test("removing a suite remotely disables an open launch dialog", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: /^booking/ }).click();
  const p = await (await request.get("/api/project")).json();
  try {
    const result = await request.put("/api/project", {
      data: {
        revision: p.revision,
        definition: { ...p.definition, suites: {} },
      },
    });
    expect(result.ok()).toBeTruthy();
    await expect(page.getByText(/This suite was removed/)).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Run suite", exact: true }),
    ).toBeDisabled();
  } finally {
    const latest = await (await request.get("/api/project")).json();
    await request.put("/api/project", {
      data: { revision: latest.revision, source: p.source },
    });
  }
});
test("late responses cannot replace another session", async ({
  page,
  request,
}) => {
  const ids = [];
  for (const selection of ["reschedule", "confirm"]) {
    const reply = await request.post("/api/runs", { data: { selection } });
    ids.push((await reply.json()).ids[0]);
  }
  await page.goto("/#" + ids[0]);
  const pin = page.getByRole("button", { name: "Pin this run" });
  await expect(pin).toBeVisible();
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/pin?*", async (route) => {
    const response = await route.fetch();
    await wait;
    await route.fulfill({ response });
  });
  const started = page.waitForRequest((req) => req.url().includes("/pin?"));
  await pin.click();
  await started;
  await page
    .getByRole("navigation")
    .getByRole("button", { name: /Confirm an existing booking/ })
    .nth(1)
    .click();
  await expect(page).toHaveURL(new RegExp(ids[1]));
  release();
  await expect(page.getByRole("button", { name: "Rejudge" })).toBeEnabled();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Confirm an existing booking",
  );
});
