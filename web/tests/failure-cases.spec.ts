import { expect, test } from "@playwright/test";

test("stage failures with fictional values and open private source evidence", async ({
  page,
  request,
}) => {
  const dataset = "curated-bookings-" + crypto.randomUUID().slice(0, 8);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  const ids = [];
  for (const _ of [0, 1]) {
    const run = await request.post("/api/runs", {
      data: { selection: "reschedule", target: "demo" },
    });
    expect(run.ok()).toBe(true);
    ids.push((await run.json()).ids[0] as string);
  }
  const dialog = page.getByRole("dialog", { name: "Datasets and test plans" });
  for (const id of ids) {
    if (!page.url().startsWith("http")) await page.goto("/#" + id);
    else
      await page.evaluate((run) => {
        location.hash = run;
      }, id);
    await page
      .getByRole("button", { name: "Create test from failure" })
      .click();
    await page.getByRole("button", { name: "Stage dataset case" }).click();
    await expect(dialog.getByLabel("Destination dataset")).toBeVisible();
    if (id === ids[0])
      await dialog.getByRole("button", { name: "Close" }).press("Enter");
  }
  const portableId = await dialog.getByLabel("Case ID").nth(1).inputValue();
  expect(portableId).not.toContain(ids[1].slice(0, 8));
  const input = dialog.getByLabel("Fictional caller input");
  const expected = dialog.getByLabel("Fictional expected value");
  for (let i = 0; i < 2; i++) {
    await input.nth(i).fill("Fictional booking request");
    await expected.nth(i).fill("Friday");
  }
  await dialog.getByLabel("Destination dataset").fill(dataset);
  const preview = dialog.getByRole("button", { name: "Preview curated cases" });
  await preview.press("Enter");
  await expect(dialog.getByRole("alert")).toContainText(
    "Case 2 · This intent and expectation already exist.",
  );
  await expect(dialog.getByRole("alert")).toBeFocused();
  await input.nth(1).fill("Move a fictional appointment");
  await preview.press("Enter");
  await expect(
    dialog.getByRole("region", { name: "Curation preview" }),
  ).toContainText("2 added · 0 unchanged");
  await page.route(
    `**/api/datasets/${dataset}/curation/preview`,
    (route) =>
      route.fulfill({ status: 409, json: { detail: "Dataset changed." } }),
    { times: 1 },
  );
  await preview.press("Enter");
  await expect(dialog.getByText("Dataset changed.")).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Save curated revision" }),
  ).toHaveCount(0);
  await preview.press("Enter");
  await expect(dialog.getByRole("status")).toContainText(
    "2 added · 0 unchanged",
  );
  const count = (await (await request.get("/api/runs")).json()).length;
  await dialog
    .getByRole("button", { name: "Save curated revision" })
    .press("Enter");
  await expect(dialog.getByRole("status")).toContainText(
    `Saved 2 cases to ${dataset}.`,
  );
  expect((await (await request.get("/api/runs")).json()).length).toBe(count);
  await expect(dialog).toHaveJSProperty(
    "scrollWidth",
    await dialog.evaluate((element) => element.clientWidth),
  );
  await dialog
    .getByRole("button", { name: "Datasets", exact: true })
    .press("Enter");
  await dialog.getByLabel("Saved dataset").selectOption(dataset);
  await dialog.getByText("Private source evidence").press("Enter");
  await dialog
    .getByRole("button", { name: new RegExp(portableId) })
    .press("Enter");
  await expect(page).toHaveURL(new RegExp(ids[1] + "\\?grade=1&attempt=1"));
});
test("a delayed curation save preserves failures staged after closing the dialog", async ({
  page,
  request,
}) => {
  const dataset = "late-curation-" + crypto.randomUUID().slice(0, 8);
  const ids: string[] = [];
  for (const _ of [0, 1]) {
    const run = await request.post("/api/runs", {
      data: { selection: "reschedule", target: "demo" },
    });
    await expect(run).toBeOK();
    ids.push((await run.json()).ids[0]);
  }
  const panel = page.getByRole("dialog", { name: "Datasets and test plans" });
  async function stage() {
    await page
      .getByRole("button", { name: "Create test from failure" })
      .click();
    await page.getByRole("button", { name: "Stage dataset case" }).click();
  }
  let release!: () => void;
  const paused = new Promise<void>((resolve) => {
    release = resolve;
  });
  let accepted = false;
  await page.route(`**/api/datasets/${dataset}/curation`, async (route) => {
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    accepted = true;
    await paused;
    await route.fulfill({ response });
  });
  try {
    await page.goto("/#" + ids[0]);
    await stage();
    await panel
      .getByLabel("Fictional caller input")
      .fill("Move a fictional booking.");
    await panel.getByLabel("Fictional expected value").fill("Friday");
    await panel.getByLabel("Destination dataset").fill(dataset);
    await panel.getByRole("button", { name: "Preview curated cases" }).click();
    await panel.getByRole("button", { name: "Save curated revision" }).click();
    await expect.poll(() => accepted).toBe(true);
    await panel.getByRole("button", { name: "Close" }).click();
    await page.evaluate((id) => {
      location.hash = id;
    }, ids[1]);
    await expect(page).toHaveURL(new RegExp(ids[1] + "$"));
    await stage();
    await expect(panel.getByLabel("Case ID")).toHaveCount(2);
    const newId = await panel.getByLabel("Case ID").last().inputValue();
    expect(newId).not.toContain(ids[1].slice(0, 8));
    release();
    await expect(panel.getByLabel("Case ID")).toHaveCount(1);
    await expect(panel.getByLabel("Case ID")).toHaveValue(newId);
  } finally {
    release();
  }
});
test("refresh a curated library and keep a historical revision selected", async ({
  page,
  request,
}) => {
  const dataset = "curation-refresh-" + crypto.randomUUID().slice(0, 8);
  const path = `/api/datasets/${dataset}`;
  async function revision(day: string, previous?: string) {
    const data = {
      format: "jsonl",
      source: JSON.stringify({
        id: "base",
        inputs: { input: day },
        expected: { expected: day },
        tags: [],
      }),
      previous,
    };
    const draft = await request.post(path + "/preview", { data });
    await expect(draft).toBeOK();
    const revision = (await draft.json()).revision;
    await expect(
      await request.put(path, { data: { ...data, revision } }),
    ).toBeOK();
    return revision;
  }
  const first = await revision("First");
  const second = await revision("Second", first);
  const launch = await request.post("/api/runs", {
    data: { selection: "reschedule", target: "demo" },
  });
  await expect(launch).toBeOK();
  await page.goto("/#" + (await launch.json()).ids[0]);
  await page.getByRole("button", { name: "Create test from failure" }).click();
  await page.getByRole("button", { name: "Stage dataset case" }).click();
  const dialog = page.getByRole("dialog", { name: "Datasets and test plans" });
  const tab = (name: string) =>
    dialog.getByRole("button", { name, exact: true });
  await tab("Launch plan").press("Enter");
  await dialog.getByLabel("Use saved cases (optional)").selectOption(dataset);
  const planRevision = dialog.getByRole("combobox", {
    name: "Dataset revision",
    exact: true,
  });
  await planRevision.selectOption(first);
  await expect(planRevision).toHaveValue(first);
  await tab("Datasets").press("Enter");
  await dialog.getByLabel("Saved dataset").selectOption(dataset);
  const picker = dialog.getByLabel("Inspect revision");
  await expect(picker).toHaveValue(second);
  await picker.selectOption(first);
  await expect(picker).toHaveValue(first);
  await tab("Curate failures").press("Enter");
  await dialog
    .getByLabel("Fictional caller input")
    .fill("Move a fictional booking");
  await dialog.getByLabel("Fictional expected value").fill("Friday");
  await dialog.getByLabel("Destination dataset").fill(dataset);
  await dialog.getByLabel("Book the requested day").uncheck();
  await tab("Preview curated cases").press("Enter");
  await tab("Save curated revision").press("Enter");
  await expect(dialog.getByRole("status")).toHaveText(
    `Saved 1 case to ${dataset}.`,
  );
  const third = (await (await request.get(path)).json()).revision;
  await tab("Launch plan").press("Enter");
  await expect(planRevision).toHaveValue(first);
  await expect(planRevision.locator("option").first()).toHaveAttribute(
    "value",
    third,
  );
  await tab("Datasets").press("Enter");
  await expect(picker).toHaveValue(first);
  await expect(picker.locator("option").first()).toHaveText(
    third.slice(0, 8) + " · Latest",
  );
  await picker.selectOption(third);
  const evidence = dialog.getByText("Private source evidence");
  await evidence.press("Enter");
  await expect(
    dialog.getByText("Cited checks · Confirm the requested day"),
  ).toBeVisible();
  await expect(
    dialog.getByText(/Cited checks.*Book the requested day/),
  ).toHaveCount(0);
});
test("a delayed dataset summary keeps a newly curated revision", async ({
  page,
  request,
}) => {
  const dataset = "merge-late-summaries-" + crypto.randomUUID().slice(0, 8);
  const run = await request.post("/api/runs", {
    data: { selection: "reschedule", target: "demo" },
  });
  await expect(run).toBeOK();
  let release!: () => void;
  const paused = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(
    "**/api/datasets",
    async (route) => {
      const response = await route.fetch();
      await paused;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  try {
    await page.goto("/#" + (await run.json()).ids[0]);
    await page
      .getByRole("button", { name: "Create test from failure" })
      .click();
    await page.getByRole("button", { name: "Stage dataset case" }).click();
    const dialog = page.getByRole("dialog", {
      name: "Datasets and test plans",
    });
    const button = (name: string) =>
      dialog.getByRole("button", { name, exact: true });
    await dialog
      .getByLabel("Fictional caller input")
      .fill("Book fictional Monday");
    await dialog.getByLabel("Fictional expected value").fill("Monday");
    await dialog.getByLabel("Destination dataset").fill(dataset);
    await button("Preview curated cases").press("Enter");
    await button("Save curated revision").press("Enter");
    await expect(dialog.getByRole("status")).toHaveText(
      `Saved 1 case to ${dataset}.`,
    );
    await button("Datasets").press("Enter");
    const summary = dialog.getByRole("option", {
      name: `${dataset} · 1 case`,
      exact: true,
    });
    await expect(summary).toHaveCount(1);
    const completed = page.waitForResponse((response) =>
      response.url().endsWith("/api/datasets"),
    );
    release();
    await completed;
    await expect(summary).toHaveCount(1);
  } finally {
    release();
  }
});
test("a late curation receipt keeps a newer imported summary", async ({
  page,
  request,
}) => {
  const dataset = "newer-import-" + crypto.randomUUID().slice(0, 8);
  const datasetPath = `/api/datasets/${dataset}`;
  const initial = {
    format: "jsonl",
    source: JSON.stringify({
      id: "original",
      inputs: { request: "Ask for the current booking" },
      expected: { reply: "Thursday" },
    }),
    previous: "",
  };
  const initialPreview = await request.post(datasetPath + "/preview", {
    data: initial,
  });
  await expect(initialPreview).toBeOK();
  const initialRevision = (await initialPreview.json()).revision;
  await expect(
    await request.put(datasetPath, {
      data: { ...initial, revision: initialRevision },
    }),
  ).toBeOK();
  const run = await request.post("/api/runs", {
    data: { selection: "reschedule", target: "demo" },
  });
  await expect(run).toBeOK();
  let release!: () => void;
  const paused = new Promise<void>((resolve) => {
    release = resolve;
  });
  let committed = false;
  await page.route(`**/api/datasets/${dataset}/curation`, async (route) => {
    const response = await route.fetch();
    await expect(response).toBeOK();
    committed = true;
    await paused;
    await route.fulfill({ response });
  });
  try {
    await page.goto("/#" + (await run.json()).ids[0]);
    await page
      .getByRole("button", { name: "Create test from failure" })
      .click();
    await page.getByRole("button", { name: "Stage dataset case" }).click();
    const dialog = page.getByRole("dialog", {
      name: "Datasets and test plans",
    });
    const button = (name: string) =>
      dialog.getByRole("button", { name, exact: true });
    await dialog.getByLabel("Fictional caller input").fill("Move a booking");
    await dialog.getByLabel("Fictional expected value").fill("Friday");
    await dialog.getByLabel("Destination dataset").fill(dataset);
    await button("Preview curated cases").press("Enter");
    await button("Save curated revision").press("Enter");
    await expect.poll(() => committed).toBe(true);

    await button("Datasets").press("Enter");
    await dialog.getByLabel("Saved dataset").selectOption(dataset);
    await expect(dialog.getByText("Inspect 2 cases")).toBeVisible();
    const saved = await (await request.get(datasetPath)).json();
    const source = [
      ...saved.cases,
      {
        id: "imported",
        inputs: { request: "Confirm a booking" },
        expected: { reply: "Friday" },
      },
    ]
      .map((item: unknown) => JSON.stringify(item))
      .join("\n");
    await dialog
      .getByRole("combobox", { name: "Format", exact: true })
      .selectOption("jsonl");
    await dialog.getByLabel("Case source").fill(source);
    await button("Preview import").press("Enter");
    await button("Save revision").press("Enter");
    const summary = dialog.getByRole("option", {
      name: `${dataset} · 3 cases`,
    });
    await expect(summary).toHaveCount(1);

    release();
    await button("Curate failures").press("Enter");
    await expect(dialog.getByRole("status")).toHaveText(
      `Saved 1 case to ${dataset}.`,
    );
    await button("Datasets").press("Enter");
    await expect(summary).toHaveCount(1);
    await expect(dialog.getByText("Inspect 3 cases")).toBeVisible();
  } finally {
    release();
  }
});
