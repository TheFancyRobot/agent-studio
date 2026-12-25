import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";

test("recheck the reported version after the suite changes", async ({
  page,
}) => {
  await page.goto("/");
  const suite = page.getByRole("button", { name: /^booking/ });
  await suite.click();
  const dialog = page.getByRole("dialog");
  const version = dialog.getByText("Agent version (optional)");
  await version.click();
  await dialog.getByLabel("Deployment label").fill("stage-1");
  await version.click();
  await page.route("**/api/project", async (route) => {
    const response = await route.fetch();
    const project = await response.json();
    project.revision = "f".repeat(64);
    project.definition.suites.booking = ["confirm"];
    await route.fulfill({ response, json: project });
  });
  await expect(dialog.getByRole("alert")).toContainText("project changed");
  await expect(
    dialog.getByRole("button", { name: "Run suite", exact: true }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await suite.click();
  await version.click();
  await expect(dialog.getByLabel("Deployment label")).toHaveValue("");
});

test("refresh deployment labels when an integration changes without editing YAML", async ({
  page,
}) => {
  await page.goto("/");
  const scenarioVersion = page.getByText("Agent version (optional)", {
    exact: true,
  });
  await scenarioVersion.press("Enter");
  await page.getByLabel("Deployment label").fill("scenario-v1");
  const suite = page.getByRole("button", { name: /^booking/ });
  await suite.click();
  const dialog = page.getByRole("dialog");
  const suiteVersion = dialog.getByText("Agent version (optional)");
  await suiteVersion.press("Enter");
  await dialog.getByLabel("Deployment label").fill("suite-v1");
  await page.route("**/api/project", async (route) => {
    const response = await route.fetch();
    const project = await response.json();
    project.integration_revision = "f".repeat(64);
    await route.fulfill({ response, json: project });
  });
  await expect(dialog.getByRole("alert")).toContainText("Integrations changed");
  await expect(
    dialog.getByRole("button", { name: "Run suite", exact: true }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await scenarioVersion.press("Enter");
  await expect(page.getByLabel("Deployment label")).toHaveValue("");
  await suite.click();
  await suiteVersion.press("Enter");
  await expect(dialog.getByLabel("Deployment label")).toHaveValue("");
});

for (const suite of [false, true]) {
  test(
    "report the agent version for a " + (suite ? "suite" : "scenario"),
    async ({ page }) => {
      if (!suite) {
        await page.emulateMedia({ colorScheme: "dark" });
        await page.setViewportSize({ width: 360, height: 800 });
      }
      await page.goto("/");
      if (suite) await page.getByRole("button", { name: /^booking/ }).click();
      const scope = suite ? page.getByRole("dialog") : page.locator("body");
      const details = scope.getByText("Agent version (optional)", {
        exact: true,
      });
      await details.press("Enter");
      const commit = scope.getByLabel("Git commit");
      await commit.fill("invalid");
      const launch = scope.getByRole("button", {
        name: suite ? "Run suite" : "Run test",
        exact: true,
      });
      await details.press("Enter");
      await launch.press("Enter");
      await expect(commit).toBeFocused();
      await commit.fill("a".repeat(64));
      await scope.getByLabel("Local edits").selectOption("modified");
      const deployment = scope.getByLabel("Deployment label");
      await deployment.fill("wrong/value");
      await launch.press("Enter");
      await expect(deployment).toBeFocused();
      await deployment.fill("stage-1");
      await page.screenshot({
        path: "test-results/version-" + suite + ".png",
        fullPage: true,
      });
      await launch.press("Enter");
      await expect(page.getByText("Git " + "a".repeat(64))).toBeVisible();
      await expect(page.getByText("Deployment · stage-1")).toBeVisible();
      await expect(page.getByText("Local edits · modified")).toBeVisible();
      expect(
        await page.evaluate(() => document.body.scrollWidth <= innerWidth),
      ).toBe(true);
      await page.getByRole("button", { name: "Set up rerun" }).click();
      await page.getByText("Agent version (optional)").press("Enter");
      await expect(page.getByLabel("Git commit")).toHaveValue("");
    },
  );
}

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
    const dialog = page.getByRole("dialog", {
      name: "Compare launches · " + selection,
    });
    const input = dialog.getByLabel(/Baseline run ID/);
    const announcement = dialog.locator('[aria-live="polite"]');
    await page.route(
      "**/api/runs/*/regressions?*",
      async (route) => {
        await input.focus();
        await expect(announcement).toHaveText("Loading results…");
        await route.continue();
      },
      { times: 1 },
    );
    await page.getByRole("button", { name: "Compare launches" }).press("Enter");
    await expect(dialog.getByText("regressed", { exact: true })).toBeVisible();
    await expect(announcement).toHaveText(
      "1 regressed · 0 recovered · 2 of 2 comparable · 0 unmatched",
    );
    await expect(announcement).toHaveCSS("display", "block");
    expect(await announcement.evaluate((node) => node.childNodes.length)).toBe(
      1,
    );
    await expect(input).toBeFocused();
    const download = page.waitForEvent("download");
    const exportButton = dialog.getByRole("button", { name: "Export JSON" });
    await exportButton.press("Enter");
    const file = await download;
    expect(file.suggestedFilename()).toBe(
      `regressions-${before[0].slice(0, 8)}-${after[0].slice(0, 8)}.json`,
    );
    const saved = JSON.parse(await readFile(await file.path(), "utf8"));
    expect(saved).toEqual(
      await (await request.get(`/api/runs/${after[1]}/regressions`)).json(),
    );
    await expect(dialog.getByText("unchanged", { exact: true })).toBeVisible();
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
    await page.screenshot({
      path: "test-results/regressions-" + theme + ".png",
    });
    await input.fill(after[0]);
    await expect(exportButton).toHaveCount(0);
    await expect(
      dialog.getByRole("button", { name: "Preview rejudging both launches" }),
    ).toHaveCount(0);
    await input.press("Enter");
    await expect(dialog.getByRole("alert")).toContainText("different launch");
    await expect(exportButton).toHaveCount(0);
    await expect(dialog.getByText("regressed", { exact: true })).toHaveCount(0);
    await input.fill(before[1]);
    const observed = {
      ...saved.rows[0].after,
      planned: 3,
      attempts: ["pass", "fail"],
      provenance: { deployment: "retell-v2" },
      deployment_checks: [{ observed: "retell-v3", matches: false }, null],
    };
    await page.route("**/regressions?baseline=" + before[1], async (route) => {
      const report = structuredClone(saved);
      report.rows[0].after = observed;
      const incomplete = report.rows[1];
      incomplete.status = "incomplete";
      Object.assign(incomplete.before, {
        outcome: "incomplete",
        attempts: null,
      });
      report.coverage.comparable = 1;
      await route.fulfill({ json: report });
    });
    await input.press("Enter");
    await expect(dialog).toContainText("Mixed · 1 of 3 passed · 1 missing");
    await expect(announcement).toHaveCount(0);
    await expect(dialog).toContainText(
      "Attempt 1 · Provider version · retell-v3",
    );
    await expect(dialog).toContainText("Differs from reported deployment");
    await expect(dialog).toContainText(
      "Attempt 2 · Provider version · Unavailable",
    );
    const nextDownload = page.waitForEvent("download");
    await exportButton.press("Enter");
    const nextFile = await nextDownload;
    const exported = JSON.parse(await readFile(await nextFile.path(), "utf8"));
    expect(exported.rows[0].after).toEqual(observed);
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    await expect(
      dialog.getByRole("button", {
        name: "Open latest run for baseline confirm, demo-fixed",
      }),
    ).toHaveText("Open latest run");
    await expect(dialog.getByText("Original grades unavailable")).toBeVisible();
    await dialog
      .getByRole("button", {
        name: "Baseline for reschedule, demo-fixed, passed",
      })
      .press("Enter");
    await expect(page).toHaveURL("/#" + before[0] + "?grade=1&attempt=1");
    await page.reload();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByLabel("Grading version")).toHaveValue("0");
    await page.getByRole("button", { name: "Compare launches" }).click();
    const baseline = page.getByLabel(/Baseline run ID/);
    await baseline.fill(after[0]);
    await baseline.press("Enter");
    await page
      .getByRole("button", { name: "Preview rejudging both launches" })
      .press("Enter");
    const joint = page.getByRole("dialog", { name: /Rejudge both launches/ });
    await expect(
      joint.getByText("Baseline " + after[0].slice(0, 8) + " · reschedule"),
    ).toBeVisible();
    await expect(
      joint.getByText("Current " + before[0].slice(0, 8) + " · reschedule"),
    ).toBeVisible();
    await page.screenshot({ path: "test-results/joint-" + theme + ".png" });
    await joint.getByRole("button", { name: "Rejudge 4 runs" }).press("Enter");
    await expect(joint.getByRole("status")).toContainText("Rejudging finished");
    await expect(joint.getByText("v3 · pass")).toBeVisible();
    expect(await joint.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
      true,
    );
  });
}

for (const theme of ["light", "dark"] as const) {
  test("rejudge a saved launch in " + theme, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 360, height: 740 });
    const { ids } = await (
      await request.post("/api/runs", { data: { selection: "booking" } })
    ).json();
    await page.goto("/#" + ids[1]);
    const launch = page.getByRole("button", { name: "Rejudge launch" });
    await launch.press("Enter");
    const dialog = page.getByRole("dialog", {
      name: "Rejudge launch · booking",
    });
    const submit = dialog.getByRole("button", { name: "Rejudge 2 runs" });
    await expect(submit).toBeEnabled();
    await expect(dialog).toContainText("v1 · fail");
    await expect(dialog).toContainText("v1 · pass");
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await launch.press("Enter");
    await expect(submit).toBeEnabled();
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
    await dialog.screenshot({ path: "test-results/grades-" + theme + ".png" });
    if (theme === "dark") {
      await request.post("/api/runs/" + ids[0] + "/rejudge", { data: {} });
      await submit.press("Enter");
      await expect(dialog.getByRole("alert")).toContainText(
        "Review the launch again",
      );
      await page.keyboard.press("Escape");
      await launch.press("Enter");
      await expect(dialog).toContainText("v2 · fail");
    }
    await submit.press("Enter");
    await expect(dialog.getByRole("status")).toHaveText("Rejudging finished");
    await expect(dialog).toContainText("v2 · pass");
    await dialog.getByRole("button", { name: "reschedule" }).press("Enter");
    await expect(page).toHaveURL("/#" + ids[0]);
    await expect(page.getByLabel("Grading version")).toHaveValue(
      theme === "dark" ? "2" : "1",
    );
    await page.getByRole("button", { name: "Check merge gate" }).click();
    await expect(
      page.getByRole("region", { name: "Launch verification" }),
    ).toContainText("Blocked");
  });
}

test("find regressions in a large launch and return to the selected original result", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await page.emulateMedia({ colorScheme: "dark" });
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
  const report = await (
    await request.get("/api/runs/" + after[1] + "/regressions")
  ).json();
  const regression = report.rows.find(
    (row: { status: string }) => row.status === "regressed",
  );
  const unchanged = report.rows.find(
    (row: { status: string }) => row.status === "unchanged",
  );
  const rows = [unchanged, regression];
  for (let n = 1; n <= 98; n++) {
    const status =
      n <= 7
        ? "regressed"
        : n <= 10
          ? "recovered"
          : n <= 14
            ? "removed"
            : "unchanged";
    rows.push({
      ...unchanged,
      scenario: "case-" + String(n).padStart(3, "0"),
      status,
      before: {
        ...unchanged.before,
        id: (1000 + n).toString(16).padStart(32, "0"),
        outcome: status === "recovered" ? "failed" : "passed",
      },
      after:
        status === "removed"
          ? null
          : {
              ...unchanged.after,
              id: (2000 + n).toString(16).padStart(32, "0"),
              outcome: status === "regressed" ? "failed" : "passed",
            },
    });
  }
  await page.route("**/api/runs/*/regressions?*", (route) =>
    route.fulfill({
      json: { ...report, rows, coverage: { comparable: 96, total: 100 } },
    }),
  );
  await page.goto("/#" + after[1]);
  await page.getByRole("button", { name: "Compare launches" }).press("Enter");
  const review = page.getByRole("dialog", { name: /Compare launches/ });
  const summary = review.getByRole("heading", {
    name: /^Launch comparison summary/,
  });
  await expect(summary).toHaveText(
    "Launch comparison summary 8 regressed · 3 recovered · 96 of 100 comparable · 4 unmatched",
  );
  await expect(
    review.getByText(
      `Baseline ${before[0].slice(0, 8)} → Current ${after[0].slice(0, 8)}`,
    ),
  ).toBeVisible();
  await expect(summary).toBeFocused();
  await expect(summary.locator("[aria-live]")).toHaveCount(0);
  const count = review.getByText(/^Showing \d+ of 100 scenarios$/);
  await expect(count).toHaveAttribute("aria-live", "off");
  const matched = review
    .getByRole("heading", { name: "Scenarios in both launches" })
    .locator("..");
  await expect(matched.getByRole("listitem").first()).toContainText(
    "regressed",
  );
  await review.getByLabel("Show results").focus();
  await review.getByLabel("Show results").selectOption("unmatched");
  await expect(count).toHaveAttribute("aria-live", "polite");
  await expect(count).toHaveText("Showing 4 of 100 scenarios");
  await expect(review.getByText("Absent", { exact: true })).toHaveCount(4);
  await review.getByLabel("Show results").selectOption("regressed");
  await expect(review.getByText("Showing 8 of 100 scenarios")).toBeVisible();
  await review.getByLabel("Sort results").selectOption("scenario");
  await expect(matched.getByRole("listitem").first()).toContainText("case-001");
  const result = review.getByRole("button", {
    name: "Current for reschedule, demo, failed",
  });
  let resume!: () => void;
  const waiting = new Promise<void>((resolve) => {
    resume = resolve;
  });
  await page.route(
    "**/api/runs/" + after[0],
    async (route) => {
      await waiting;
      await route.continue();
    },
    { times: 1 },
  );
  try {
    await result.press("Enter");
    await expect(
      page.getByRole("heading", { level: 1, name: "Opening run…" }),
    ).toBeFocused();
  } finally {
    resume();
  }
  await expect(page).toHaveURL("/#" + after[0] + "?grade=1&attempt=1");
  await expect(
    page.getByRole("heading", { level: 1, name: "Reschedule an appointment" }),
  ).toBeFocused();
  await expect(
    page.getByRole("button", {
      name: /Expected day = Friday. Received Thursday/,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Back to launch comparison" })
    .press("Enter");
  await expect(review.getByLabel("Baseline run ID (optional)")).toHaveValue(
    before[0],
  );
  await expect(review.getByLabel("Show results")).toHaveValue("regressed");
  await expect(review.getByLabel("Sort results")).toHaveValue("scenario");
  await expect(result).toBeFocused();
  await expect(result).toBeInViewport();
  await expect(review.getByText("Showing 8 of 100 scenarios")).toBeVisible();
  const search = review.getByRole("searchbox", { name: "Find a scenario" });
  await search.fill("nothing-matches");
  await expect(
    review.getByText("No scenarios match these filters."),
  ).toBeVisible();
  await search.fill("reschedule");
  await expect(review.getByText("Showing 1 of 100 scenarios")).toBeVisible();
  await expect(review).toHaveJSProperty(
    "scrollWidth",
    await review.evaluate((el) => el.clientWidth),
  );
  // Repeated inspections of the same run still have separate Back entries.
  await page.goto("/#" + after[0]);
  for (const query of ["reschedule", "res"]) {
    await page.getByRole("button", { name: "Compare launches" }).press("Enter");
    await search.fill(query);
    await result.press("Enter");
    await expect(review).toHaveCount(0);
  }
  await page.goBack();
  await expect(search).toHaveValue("res");
  await page.goBack();
  await expect(search).toHaveValue("reschedule");
  await expect(result).toBeFocused();
});
