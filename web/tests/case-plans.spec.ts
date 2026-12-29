import { expect, test } from "@playwright/test";

test.afterEach(async ({ request }) => {
  const project = await (await request.get("/api/project")).json();
  project.definition.scenarios = project.definition.scenarios.filter(
    (scenario: { id: string }) =>
      !/^case-plan-fixture-(light|dark)$/.test(scenario.id),
  );
  await expect(
    await request.put("/api/project", {
      data: { revision: project.revision, definition: project.definition },
    }),
  ).toBeOK();
});

for (const colorScheme of ["light", "dark"] as const) {
  test(
    "preview case imports and recover a mock launch plan in " + colorScheme,
    async ({ page, request }) => {
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 320, height: 780 });
      await page.goto("/");
      if (colorScheme === "dark")
        await page
          .getByRole("button", { name: "Toggle navigation" })
          .press("Enter");
      await page
        .getByRole("button", { name: "Datasets and test plans" })
        .press("Enter");
      const dialog = page.getByRole("dialog", {
        name: "Datasets and test plans",
      });
      const name = "booking-" + colorScheme;
      await dialog.getByLabel("Dataset name").fill(name);
      await dialog.getByLabel("Import file (optional)").setInputFiles({
        name: "invalid.csv",
        mimeType: "text/csv",
        buffer: Buffer.from([0xc3, 0x28]),
      });
      await expect(dialog.getByRole("alert")).toContainText("UTF-8");
      await dialog
        .getByLabel("Case source")
        .fill("id,input.day\ncase-a,Friday\ncase-a,Thursday");
      await dialog
        .getByRole("button", { name: "Preview import" })
        .press("Enter");
      await expect(dialog.getByRole("alert")).toContainText(
        "Row 3 · Duplicate case ID",
      );
      await expect(
        dialog.getByRole("button", { name: "Save revision" }),
      ).toHaveCount(0);
      await dialog
        .getByLabel("Case source")
        .fill("id,input.day,tags\ncase-a,Friday,booking");
      await dialog
        .getByRole("button", { name: "Preview import" })
        .press("Enter");
      await expect(dialog.getByRole("status")).toContainText(
        "1 case · 1 added",
      );
      const before = (await (await request.get("/api/runs")).json()).length;
      await expect(await request.get("/api/datasets/" + name)).not.toBeOK();
      await dialog
        .getByRole("button", { name: "Save revision" })
        .press("Enter");
      await expect(dialog.getByRole("status")).toContainText(
        "Saved dataset revision",
      );
      const project = await (await request.get("/api/project")).json();
      const template = {
        ...project.definition.scenarios[0],
        id: "case-plan-fixture-" + colorScheme,
        name: "Case plan fixture in " + colorScheme,
      };
      project.definition.scenarios.push(template);
      template.turns = [
        "I need to move my appointment.",
        "{{input.day}} morning, please.",
      ];
      const updated = await request.put("/api/project", {
        data: { revision: project.revision, definition: project.definition },
      });
      expect(updated.ok()).toBe(true);
      await dialog
        .getByRole("button", { name: "Launch plan", exact: true })
        .press("Enter");
      await dialog.getByLabel("Use saved cases (optional)").selectOption(name);
      await dialog.getByLabel("Scenario template").selectOption(template.id);
      await dialog
        .getByRole("button", { name: "Preview launch plan" })
        .press("Enter");
      const review = dialog.getByRole("region", {
        name: "Launch plan preview",
      });
      await expect(review).toContainText(
        "2 planned attempts · local mock text",
      );
      await review.getByText("Inspect resolved cases").press("Enter");
      await expect(
        review.getByText("Friday morning, please.", { exact: true }),
      ).toBeVisible();
      expect((await (await request.get("/api/runs")).json()).length).toBe(
        before,
      );
      const path = "**/api/launch-plans";
      const keys: string[] = [];
      await page.route(path, async (route) => {
        keys.push(route.request().postDataJSON().key);
        if (keys.length === 1) {
          return route.fulfill({
            status: 422,
            json: {
              reason: "queue_full",
              detail: "Wait for active runs and retry.",
            },
          });
        }
        if (keys.length === 2) {
          expect((await route.fetch()).status()).toBe(202);
          return route.abort();
        }
        return route.continue();
      });
      await review
        .getByRole("button", { name: "Start 2 attempts" })
        .press("Enter");
      await expect(dialog.getByRole("alert")).toContainText(
        "Wait for active runs",
      );
      const retry = review.getByRole("button", { name: "Retry same request" });
      await retry.press("Enter");
      await expect(dialog.getByRole("alert")).toContainText(
        "Can’t reach Studio",
      );
      await expect(retry).toBeEnabled();
      await retry.press("Enter");
      const receipt = dialog.getByRole("region", { name: "Launch receipt" });
      await expect(receipt.getByRole("status")).toContainText(
        "2 of 2 runs finished",
      );
      expect(keys).toHaveLength(3);
      expect(new Set(keys).size).toBe(1);
      expect((await (await request.get("/api/runs")).json()).length).toBe(
        before + 2,
      );
      await expect(dialog).toHaveJSProperty(
        "scrollWidth",
        await dialog.evaluate((element) => element.clientWidth),
      );
      await receipt
        .getByRole("button", { name: /Open run/ })
        .last()
        .press("Enter");
      await expect(dialog).toHaveCount(0);
      await expect(
        page.getByText(/Dataset .*revision .*case case-a/),
      ).toBeVisible();
      const rejudge = page.getByRole("button", {
        name: "Rejudge",
        exact: true,
      });
      await expect(rejudge).toBeEnabled();
      await rejudge.press("Enter");
      await expect(page.getByLabel("Grading version")).toHaveValue("1");
      await page
        .getByRole("button", { name: "Plan another test" })
        .press("Enter");
      await expect(dialog.getByLabel("Use saved cases (optional)")).toHaveValue(
        name,
      );
      await expect(dialog.getByLabel("Scenario template")).toHaveValue(
        template.id,
      );
      await expect(dialog.getByLabel("Dataset revision")).toBeVisible();
    },
  );
}

test("a response from a closed plan preserves the next plan recovery key", async ({
  page,
}) => {
  let releaseFirst!: () => void;
  const held = new Promise<void>((resolve) => {
    releaseFirst = resolve;
  });
  const keys: string[] = [];
  await page.route("**/api/launch-plans", async (route) => {
    keys.push(route.request().postDataJSON().key);
    if (keys.length !== 1) return route.abort();
    const response = await route.fetch();
    await held;
    await route.fulfill({ response });
  });
  await page.goto("/");
  const open = page.getByRole("button", { name: "Datasets and test plans" });
  const dialog = page.getByRole("dialog", { name: "Datasets and test plans" });
  async function setup() {
    await dialog
      .getByRole("button", { name: "Launch plan", exact: true })
      .click();
    await dialog
      .getByRole("combobox", { name: /^Scenario or suite/ })
      .selectOption("reschedule");
    await dialog.getByRole("button", { name: "Preview launch plan" }).click();
    await dialog.getByRole("button", { name: "Start 2 attempts" }).click();
  }
  try {
    await open.click();
    await setup();
    await expect.poll(() => keys.length).toBe(1);
    await dialog.getByRole("button", { name: "Close" }).click();
    await open.click();
    await dialog
      .getByRole("button", { name: "Launch plan", exact: true })
      .click();
    page.once("dialog", (confirm) => confirm.accept());
    await dialog.getByRole("button", { name: "Discard recovery key" }).click();
    await setup();
    await expect(dialog.getByRole("alert")).toContainText("Can’t reach Studio");
    const oldResponse = page.waitForResponse(
      (response) =>
        response.request().postDataJSON()?.key === keys[0] &&
        response.url().endsWith("/api/launch-plans"),
    );
    releaseFirst();
    await (await oldResponse).finished();
    await page.reload();
    await open.click();
    await dialog
      .getByRole("button", { name: "Launch plan", exact: true })
      .click();
    await expect(dialog.getByRole("status")).toContainText(keys[1]);
  } finally {
    releaseFirst();
  }
});

test("optionally follow the booking walkthrough and resume without running again", async ({
  page,
  request,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto("/");
  const dialog = page.getByRole("dialog", { name: "Datasets and test plans" });
  async function openGuide() {
    await page
      .getByRole("button", { name: "Toggle navigation" })
      .press("Enter");
    await page
      .getByRole("button", { name: "Datasets and test plans" })
      .press("Enter");
    await dialog
      .getByRole("button", { name: "Launch plan", exact: true })
      .press("Enter");
    await dialog
      .getByText("Booking walkthrough", { exact: true })
      .press("Enter");
  }
  const count = async () =>
    (await (await request.get("/api/runs")).json()).length;
  const before = await count();
  await openGuide();
  await dialog
    .getByRole("button", { name: "Prepare booking comparison" })
    .press("Enter");
  await dialog
    .getByLabel("Change reference (optional)")
    .fill("walkthrough-fixture");
  await dialog
    .getByRole("button", { name: "Preview launch plan" })
    .press("Enter");
  const preview = dialog.getByRole("region", { name: "Launch plan preview" });
  await expect(preview).toContainText("2 planned attempts · local mock text");
  await preview.getByText("Inspect resolved cases").press("Enter");
  await expect(
    preview.getByText(/Friday/, { exact: false }).first(),
  ).toBeVisible();
  expect(await count()).toBe(before);
  await preview
    .getByRole("button", { name: "Start 2 attempts" })
    .press("Enter");
  const receipt = dialog.getByRole("region", { name: "Launch receipt" });
  await expect(receipt.getByRole("status")).toContainText(
    "2 of 2 runs finished",
  );
  await page.reload();
  await openGuide();
  await dialog
    .getByRole("button", { name: "Resume booking walkthrough" })
    .press("Enter");
  await expect(receipt.getByRole("status")).toContainText(
    "2 of 2 runs finished",
  );
  expect(await count()).toBe(before + 2);
  await dialog
    .getByRole("button", { name: "Prepare booking comparison" })
    .press("Enter");
  await dialog
    .getByRole("button", { name: "Preview launch plan" })
    .press("Enter");
  await expect(preview).toContainText("2 planned attempts");
  const project = await (await request.get("/api/project")).json();
  await expect(
    await request.put("/api/project", {
      data: {
        revision: project.revision,
        source: project.source + "\n# Another client edited the project.\n",
      },
    }),
  ).toBeOK();
  await preview
    .getByRole("button", { name: "Start 2 attempts" })
    .press("Enter");
  await expect(dialog.getByRole("alert")).toContainText(
    "launch preview changed",
  );
  await dialog
    .getByRole("button", { name: "Resume booking walkthrough" })
    .press("Enter");
  await expect(receipt.getByRole("status")).toContainText(
    "2 of 2 runs finished",
  );
  expect(await count()).toBe(before + 2);
  await dialog
    .getByRole("button", { name: "Open demo evidence" })
    .press("Enter");
  await page
    .getByRole("button", { name: "Compare launches", exact: true })
    .press("Enter");
  await expect(
    page
      .getByRole("dialog", { name: /Compare launches/ })
      .getByRole("heading", { name: /^Launch comparison summary/ }),
  ).toContainText("1 regressed");
});

test("find a walkthrough confirmed after its launch dialog reopened", async ({
  page,
}) => {
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let key = "";
  await page.route("**/api/launch-plans", async (route) => {
    const response = await route.fetch();
    key = route.request().postDataJSON().key;
    await held;
    await route.fulfill({ response });
  });
  await page.goto("/");
  const open = page.getByRole("button", { name: "Datasets and test plans" });
  const dialog = page.getByRole("dialog", { name: "Datasets and test plans" });
  async function openWalkthrough() {
    await open.click();
    await dialog
      .getByRole("button", { name: "Launch plan", exact: true })
      .click();
    await dialog.getByText("Booking walkthrough", { exact: true }).click();
  }
  try {
    await openWalkthrough();
    await dialog
      .getByRole("button", { name: "Prepare booking comparison" })
      .click();
    await dialog.getByRole("button", { name: "Preview launch plan" }).click();
    await dialog.getByRole("button", { name: "Start 2 attempts" }).click();
    await expect.poll(() => key).not.toBe("");
    await dialog.getByRole("button", { name: "Close" }).click();
    await openWalkthrough();
    const find = dialog.getByRole("button", {
      name: "Find pending booking receipt",
    });
    await expect(find).toBeVisible();
    release();
    await expect
      .poll(() =>
        page.evaluate(() => sessionStorage.getItem("bookingWalkthrough")),
      )
      .toBe(key);
    await find.click();
    await expect(
      dialog.getByRole("button", { name: "Open demo evidence" }),
    ).toBeVisible();
    await expect(find).toHaveCount(0);
  } finally {
    release();
  }
});

test("inspect one trend and return to its original evidence link", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  const first = project.definition.scenarios[0];
  const body = {
    format: "jsonl",
    source: JSON.stringify({
      id: "trend-fixture",
      inputs: {},
      expected: {},
      tags: [],
    }),
  };
  const dataset = "/api/datasets/trend-fixture";
  const preview = await request.post(dataset + "/preview", { data: body });
  await expect(preview).toBeOK();
  const revision = (await preview.json()).revision;
  await expect(
    await request.put(dataset, { data: { ...body, revision } }),
  ).toBeOK();
  const selection = {
    selection: first.id,
    dataset: "trend-fixture",
    dataset_revision: revision,
    targets: ["demo-fixed", "demo"],
    attempts: 1,
    change: "trend-release",
  };
  const plan = await request.post("/api/launch-plans/preview", {
    data: selection,
  });
  await expect(plan).toBeOK();
  const receipt = await request.post("/api/launch-plans", {
    data: {
      selection,
      preview: (await plan.json()).preview,
      key: "trend-fixture",
    },
  });
  await expect(receipt).toBeOK();
  const id = (await receipt.json()).launches[0].ids[0];
  await expect
    .poll(
      async () => (await (await request.get("/api/runs/" + id)).json()).busy,
    )
    .toBe(false);

  await expect(
    await request.post("/api/runs/" + id + "/rejudge", { data: {} }),
  ).toBeOK();
  await expect
    .poll(
      async () =>
        (await (await request.get("/api/runs/" + id)).json()).grades.length,
    )
    .toBe(2);

  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto("/");
  await page.getByRole("button", { name: "Toggle navigation" }).press("Enter");
  await page
    .getByRole("button", { name: "Changes", exact: true })
    .press("Enter");
  const dialog = page.getByRole("dialog", { name: "Changes" });
  await dialog.getByRole("button", { name: "Release trends" }).press("Enter");
  const trends = dialog.getByRole("region", { name: "Release trends" });
  const cohort = trends.getByText(/trend-fixture · trend-fixture · demo-fixed/);
  await cohort.press("Enter");
  await expect(
    trends.getByText(/1 of 1 decisive attempts passed · 1 planned/),
  ).toBeVisible();
  const run = await (await request.get("/api/runs/" + id)).json();
  const times = run.attempts[0].events
    .filter((event: { kind: string }) => event.kind === "agent")
    .map((event: { latency_ms: number }) => event.latency_ms)
    .sort((a: number, b: number) => a - b);
  expect(times).toHaveLength(2);
  for (const colorScheme of ["dark", "light"] as const) {
    await page.emulateMedia({ colorScheme });
    await expect(
      trends.getByText(
        `Reply time · 2 of 2 measured · p50 ${times[0]} ms · p95 ${times[1]} ms`,
        { exact: true },
      ),
    ).toBeVisible();
    expect(
      await dialog.evaluate((node) => node.scrollWidth <= node.clientWidth),
    ).toBe(true);
  }
  const evidence = trends.getByRole("button", {
    name: `Run ${id.slice(0, 8)} for trend-release`,
    exact: true,
  });
  await expect(evidence).toHaveAttribute("data-trend-run", id);
  await evidence.press("Enter");
  await expect(page).toHaveURL(new RegExp(id + "[?]grade=1&attempt=1$"));
  await page
    .getByRole("button", { name: "Back to changes", exact: false })
    .press("Enter");
  await expect(evidence).toBeFocused();
  await evidence.press("Enter");
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/release-trends", async (route) => {
    const result = await route.fetch();
    await held;
    await route.fulfill({ response: result });
  });
  try {
    await page
      .getByRole("button", { name: "Back to changes", exact: false })
      .press("Enter");
    await dialog.getByRole("searchbox", { name: "Find a change" }).focus();
    await page.keyboard.press("Tab");
    const search = dialog.getByRole("button", { name: "Search", exact: true });
    await expect(search).toBeFocused();
    release();
    await expect(evidence).toBeVisible();
    await expect(search).toBeFocused();
  } finally {
    release();
  }

  await dialog.getByRole("button", { name: "Release trends" }).press("Enter");
  await page.route("**/api/release-trends", async (route) => {
    const json = await (await route.fetch()).json();
    const group = json.cohorts.find(
      (g: { case: string; target: string }) =>
        g.case === "trend-fixture" && g.target === "demo-fixed",
    );
    group.id = "c".repeat(64);
    group.graded = false;
    Object.assign(group.releases[0], {
      planned: 2,
      passed: 0,
      errors: 1,
      unjudged: 1,
      missing: 1,
    });
    await route.fulfill({ json });
  });
  await dialog.getByRole("button", { name: "Release trends" }).press("Enter");
  const incomplete = trends.getByText(
    /trend-fixture · trend-fixture · demo-fixed .*No original grade/,
  );
  await incomplete.press("Enter");
  await expect(
    trends.getByText(
      "No decisive attempts · 2 planned · 1 unjudged · 1 missing",
    ),
  ).toBeVisible();
  await expect(
    trends.getByText("Runs · 1 total · 1 with errors · 0 cancelled"),
  ).toBeVisible();
  await trends
    .getByRole("button", {
      name: `Latest for run ${id.slice(0, 8)} for trend-release`,
    })
    .press("Enter");
  await expect(page).toHaveURL("/#" + id);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(
    "confirm a configured voice plan in " + colorScheme,
    async ({ page, request }) => {
      const { targets } = await (await request.get("/api/project")).json();
      test.skip(
        !process.env.CI && !targets.websocket,
        "Install the voice extra",
      );
      const name = "voice-plan-" + colorScheme;
      const body = { format: "csv", source: "id\nappointment" };
      const path = "/api/datasets/" + name;
      const { revision } = await (
        await request.post(path + "/preview", { data: body })
      ).json();
      await expect(
        await request.put(path, { data: { ...body, revision } }),
      ).toBeOK();

      await page.emulateMedia({ colorScheme });
      await page.setViewportSize({ width: 320, height: 800 });
      await page.goto("/");
      await page
        .getByRole("button", { name: "Toggle navigation" })
        .press("Enter");
      await page
        .getByRole("button", { name: "Datasets and test plans" })
        .press("Enter");
      const dialog = page.getByRole("dialog", {
        name: "Datasets and test plans",
      });
      await dialog
        .getByRole("button", { name: "Launch plan", exact: true })
        .press("Enter");
      const audio = dialog.getByRole("checkbox", { name: /websocket/ });
      await expect(audio).toHaveCount(0);
      await dialog.getByLabel("Use saved cases (optional)").selectOption(name);
      await dialog.getByLabel("Scenario template").selectOption("confirm");
      await expect(audio).not.toBeChecked();
      for (const target of ["demo", "demo-fixed"]) {
        await dialog
          .getByRole("checkbox", { name: target, exact: true })
          .press("Space");
      }
      await audio.press("Space");
      const preview = dialog.getByRole("button", {
        name: "Preview launch plan",
      });
      await preview.press("Enter");
      const review = dialog.getByRole("region", {
        name: "Launch plan preview",
      });
      await expect(review).toContainText("websocket · audio");
      await expect(review).toContainText("Caller voice");
      await expect(review).toContainText("Reply transcription");
      const start = review.getByRole("button", {
        name: "Start 1 attempt",
        exact: true,
      });
      const approve = review.getByRole("checkbox", {
        name: /I approve sending 1 attempt/,
      });
      await expect(start).toBeDisabled();
      await approve.press("Space");
      await expect(start).toBeEnabled();
      await dialog.getByLabel("Change reference (optional)").fill(name);
      await expect(review).toHaveCount(0);
      await preview.press("Enter");
      await expect(approve).not.toBeChecked();
      await expect(dialog).toHaveJSProperty(
        "scrollWidth",
        await dialog.evaluate((el) => el.clientWidth),
      );
      await approve.press("Space");
      const starts: unknown[] = [];
      await page.route("**/api/launch-plans", async (route) => {
        starts.push(route.request().postDataJSON());
        if (starts.length === 1) {
          expect((await route.fetch()).status()).toBe(202);
          return route.abort();
        }
        return route.continue();
      });
      await expect(approve).toBeChecked();
      await start.press("Enter");
      const retry = review.getByRole("button", { name: "Retry same request" });
      await expect(retry).toBeEnabled();
      await retry.press("Enter");
      await expect.poll(() => starts.length).toBe(2);
      expect(starts[0]).toMatchObject({
        confirm_external: true,
        selection: { targets: ["websocket"] },
      });
      expect(starts[1]).toEqual(starts[0]);
      const receipt = dialog.getByRole("region", { name: "Launch receipt" });
      await expect(receipt).toContainText("passed", { timeout: 20000 });
      await expect(
        receipt.getByRole("button", { name: /Open run/ }),
      ).toHaveCount(1);
    },
  );
}
