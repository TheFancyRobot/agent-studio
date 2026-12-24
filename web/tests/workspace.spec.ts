import { test, expect, type Page } from "@playwright/test";
import { openSections } from "./sections";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

test("skip 200 rows, select a scenario, and return to search", async ({
  page,
  request,
}) => {
  const p = await (await request.get("/api/project")).json();
  p.definition.scenarios = Array.from({ length: 100 }, (_, i) => ({
    ...p.definition.scenarios[1],
    id: "case-" + i,
    name: "Example " + i,
  }));
  p.definition.suites = {};
  const rows = Array.from({ length: 100 }, (_, i) => ({
    id: i.toString(16).padStart(32, "0"),
    name: "Test",
    target: "demo",
    started: "2026-01-01",
    verdict: "pass",
  }));
  await page.route("**/api/project", (r) => r.fulfill({ json: p }));
  await page.route("**/api/runs", (r) => r.fulfill({ json: rows }));
  await page.goto("/");
  const search = page.getByLabel("Search workspace");
  const heading = page.getByRole("heading", { level: 1 });
  await search.press("Tab");
  await expect(button(page, "Skip results")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(heading).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(button(page, "Edit")).toBeFocused();
  await heading.press("Shift+Tab");
  await expect(button(page, "Back to search")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(search).toBeFocused();
  await search.fill("case-99");
  await expect(page.getByRole("navigation").getByRole("status")).toHaveText(
    "1 match",
  );
  const row = button(page, "Example 99");
  await row.press("Enter");
  await expect(row).toHaveAttribute("aria-current", "page");
  await expect(heading).toBeFocused();
  await expect(heading).toHaveText("Example 99");
  await button(page, "Clear search").click();
  await expect(search).toHaveValue("");
  await expect(search).toBeFocused();
});

test("return to search with a reduced phone viewport", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 320 });
  await page.goto("/");
  await button(page, "Toggle navigation").press("Enter");
  const search = page.getByLabel("Search workspace");
  await search.fill("confirm");
  await search.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(search).toBeFocused();
  await expect(search).toHaveValue("confirm");
  await expect(search).toBeInViewport({ ratio: 1 });
});

test("search explains its scope and opens an older match from all runs", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const row = {
    ...(await (await request.get("/api/runs")).json())[0],
    owner: "Earlier QA",
    disposition: "resolved",
  };
  const recent = Array.from({ length: 100 }, (_, i) => ({
    ...row,
    id: i.toString(16).padStart(32, "0"),
    owner: "Other",
  }));
  await page.route("**/api/runs", (r) => r.fulfill({ json: recent }));
  await page.route("**/api/runs?*", (r) => {
    const params = new URL(r.request().url()).searchParams;
    const results =
      params.get("search") === "Earlier QA" ? [row] : [...recent, row];
    const offset = Number(params.get("offset"));
    return r.fulfill({ json: results.slice(offset, offset + 100) });
  });
  await page.goto("/");
  await page.getByLabel("Search workspace").fill("Earlier QA");
  const nav = page.getByRole("navigation");
  await expect(nav).toContainText("No matches");
  await expect(nav).toContainText("100 most recent runs");
  await button(page, "Search all runs").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("searchbox")).toHaveValue("Earlier QA");
  await expect(dialog.getByText("Showing runs 1–1")).toBeVisible();
  await dialog.getByRole("searchbox").fill("");
  await dialog.getByRole("searchbox").press("Enter");
  await button(page, "Next").press("Enter");
  await expect(dialog.getByText("Showing runs 101–101")).toBeFocused();
  await button(page, "Previous").press("Enter");
  await expect(dialog.getByText("Showing runs 1–100")).toBeFocused();
  await button(page, "Next").press("Enter");
  await expect(dialog.getByText("Showing runs 101–101")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(
    dialog.getByRole("button", { name: /Earlier QA/ }),
  ).toBeFocused();
  await dialog.getByRole("button", { name: /Earlier QA/ }).press("Enter");
  await expect(page).toHaveURL(new RegExp(ids[0] + "$"));
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
});

test("same-minute runs retain target, time, ID and change", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const row = {
    ...(await (await request.get("/api/runs")).json())[0],
    change: "release Straße",
    target: "demo",
    owner: "Latest owner",
    disposition: "resolved",
  };
  const path = "/api/runs/" + ids[0];
  const detail = await (await request.get(path)).json();
  detail.triage = [
    { owner: "Previous owner", disposition: "investigating", grade: 1 },
  ];
  await page.route("**" + path, (r) => r.fulfill({ json: detail }));
  await page.route("**/api/runs", (r) =>
    r.fulfill({ json: [row, { ...row, id: "deadbeef".repeat(4) }] }),
  );
  await page.goto("/#" + ids[0]);
  const nav = page.getByRole("navigation");
  const current = nav.getByRole("button", {
    name: new RegExp(ids[0].slice(0, 8)),
  });
  await expect(current).toHaveAttribute("aria-current", "page");
  await expect(current.locator("time")).toHaveAttribute(
    "datetime",
    row.started,
  );
  await expect(current).toContainText("demo");
  await expect(current).toContainText("release");
  await expect(current).toContainText("resolved · Latest owner");
  await expect(nav.getByText("deadbeef", { exact: true })).toBeAttached();
  const search = page.getByLabel("Search workspace");
  await search.fill(row.name + " " + row.scenario);
  await expect(nav).toContainText("No recent runs match.");
  await search.fill("STRASSE");
  await expect(current).toBeVisible();
  await search.fill("latest owner");
  await expect(current).toBeVisible();
  await current.focus();
  await expect(current).toHaveAccessibleDescription(new RegExp(ids[0]));
});

for (const colorScheme of ["light", "dark"] as const)
  test(
    "workspace search contrast and enlarged navigation in " + colorScheme,
    async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.goto("/");
      const search = page.getByLabel("Search workspace");
      for (const state of ["placeholder", "focus", "typed", "disabled"]) {
        if (state === "focus") await search.focus();
        if (state === "typed") await search.fill("demo");
        if (state === "disabled")
          await search.evaluate((el: HTMLInputElement) => (el.disabled = true));
        const ratio = await search.evaluate(
          (el, placeholder) => {
            const style = getComputedStyle(
              el,
              placeholder ? "::placeholder" : null,
            );
            const canvas = document.createElement("canvas").getContext("2d")!;
            function lightness(color: string, alpha = 1) {
              canvas.fillStyle = color;
              canvas.globalAlpha = alpha;
              canvas.fillRect(0, 0, 1, 1);
              const [r, g, b] = Array.from(canvas.getImageData(0, 0, 1, 1).data)
                .map((v) => v / 255)
                .map((v) =>
                  v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
                );
              return 0.2126 * r + 0.7152 * g + 0.0722 * b;
            }
            const bg = lightness(
              getComputedStyle(el.parentElement!).backgroundColor,
            );
            const fg = lightness(style.color, Number(style.opacity));
            return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
          },
          state === "placeholder" || state === "focus",
        );
        expect(ratio, state).toBeGreaterThanOrEqual(4.5);
      }
      await page.setViewportSize({ width: 320, height: 740 });
      await page.evaluate(
        () => (document.documentElement.style.fontSize = "200%"),
      );
      await expect(page.locator("body")).toHaveCSS("font-size", "28px");
      const settings = button(page, "Settings");
      await expect(settings).toBeInViewport({ ratio: 1 });
      for (const control of [settings, button(page, "Toggle navigation")]) {
        const box = await control.boundingBox();
        expect(Math.min(box!.width, box!.height)).toBeGreaterThanOrEqual(44);
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBe(320);
      await settings.press("Enter");
      await expect(button(page, "Back to workspace")).toBeInViewport({
        ratio: 1,
      });
      await button(page, "Back to workspace").click();
      await button(page, "Edit").press("Enter");
      await openSections(page);
      const editor = page.locator(".editor-body");
      expect(
        await editor.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBeTruthy();
      const rate = page.getByLabel("Required pass rate (%)");
      await rate.focus();
      await expect(rate).toBeInViewport({ ratio: 1 });
      await page.setViewportSize({ width: 320, height: 375 });
      const save = button(page, "Save changes");
      await save.focus();
      await expect(save).toBeInViewport({ ratio: 1 });
    },
  );

test("finished run slows down, refreshes on return and keeps search focus", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const path = "/api/runs/" + ids[0];
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBeFalsy();
  let reads = 0;
  await page.route("**" + path, (r) => {
    reads++;
    return r.continue();
  });
  await page.goto("/#" + ids[0]);
  await expect(button(page, "Set up rerun")).toBeVisible();
  const search = page.getByLabel("Search workspace");
  await search.focus();
  await page.waitForTimeout(6200);
  expect(reads).toBeLessThanOrEqual(3);
  const change = await request.post(path + "/triage", {
    data: {
      revision: 0,
      grade: 1,
      owner: "Second client",
      disposition: "investigating",
      note: "Please check",
    },
  });
  expect(change.ok()).toBeTruthy();
  const refreshed = page.waitForResponse("**" + path, { timeout: 1500 });
  await page.evaluate(() =>
    document.dispatchEvent(new Event("visibilitychange")),
  );
  await refreshed;
  await expect(page.getByRole("navigation")).toContainText("Second client");
  await expect(search).toBeFocused();
});

test("following an external launch keeps the phone search open", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 375, height: 740 });
  await page.goto("/");
  await button(page, "Toggle navigation").click();
  await page.getByRole("checkbox", { name: "Follow" }).check();
  const search = page.getByLabel("Search workspace");
  await search.fill("confirm");
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  await expect(page).toHaveURL(new RegExp(ids[0] + "$"));
  await expect(search).toBeFocused();
  await expect(search).toHaveValue("confirm");
});
