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
      await page.getByRole("button", { name: "Run again" }).click();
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
    await page.getByRole("button", { name: "Compare launches" }).press("Enter");
    const dialog = page.getByRole("dialog", {
      name: "Compare launches · " + selection,
    });
    await expect(dialog.getByText("regressed", { exact: true })).toBeVisible();
    await expect(dialog.getByRole("status")).toContainText(
      "1 regressed · 0 recovered · 2 of 2 comparable",
    );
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
    const input = dialog.getByLabel(/Baseline run ID/);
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
    await page.route("**/regressions?baseline=" + before[1], async (route) => {
      const report = structuredClone(saved);
      Object.assign(report.rows[0].after, {
        planned: 3,
        attempts: ["pass", "fail"],
      });
      await route.fulfill({ json: report });
    });
    await input.press("Enter");
    await expect(dialog).toContainText("Mixed · 1 of 3 passed · 1 missing");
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
