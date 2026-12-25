import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

for (const colorScheme of ["light", "dark"] as const) {
  test(
    "start empty, then choose a scenario or examples in " + colorScheme,
    async ({ page, request }) => {
      const project = async () => (await request.get("/api/project")).json();
      const original = await project();
      const empty = "version: 1\nproject: Agent tests\nscenarios: []\n";
      const save = async (source: string) => {
        const response = await request.put("/api/project", {
          data: { revision: (await project()).revision, source },
        });
        expect(response.ok()).toBeTruthy();
      };
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(e.message));
      const launches: string[] = [];
      page.on("request", (r) => {
        if (r.method() === "POST" && r.url().endsWith("/api/runs"))
          launches.push(r.url());
      });
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await save(empty);
      try {
        await page.goto("/");
        const create = button(page, "Create scenario");
        const examples = button(page, "Add example scenarios");
        await expect(
          page.getByRole("heading", { name: "Create your first scenario" }),
        ).toBeVisible();
        await expect(button(page, "Run test")).toHaveCount(0);
        await expect(page.getByRole("banner")).not.toContainText("Agent tests");
        for (const [width, height] of [
          [1280, 800],
          [375, 667],
          [667, 375],
          [780, 900],
          [781, 900],
        ]) {
          await page.setViewportSize({ width, height });
          await examples.focus();
          await expect(examples).toBeInViewport();
          expect(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          ).toBeTruthy();
        }
        await create.press("Enter");
        await page.keyboard.press("Escape");
        await expect(create).toBeFocused();
        expect((await project()).source).toBe(empty);
        if (colorScheme === "light") {
          await create.click();
          await page.getByLabel("Name", { exact: true }).fill("First response");
          await page.getByLabel("Scenario ID").fill("first");
          await page.getByLabel("Turn 1", { exact: true }).fill("Hello");
          await button(page, "Save changes").click();
          await expect(
            page.getByRole("heading", { name: "First response" }),
          ).toBeVisible();
          expect(
            (await project()).definition.scenarios.map(
              (s: { id: string }) => s.id,
            ),
          ).toEqual(["first"]);
        } else {
          await examples.press("Enter");
          await expect(
            page.getByRole("heading", { name: "Reschedule an appointment" }),
          ).toBeVisible();
          expect((await project()).definition.suites).toEqual({
            booking: ["reschedule", "confirm"],
          });
          await expect(
            page.getByRole("combobox", { name: "Target", exact: true }),
          ).toHaveValue("demo");
        }
        await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
        await expect(button(page, "Run test")).toBeEnabled();
        await page.reload();
        await expect(button(page, "Run test")).toBeEnabled();
        await expect(examples).toHaveCount(0);
        expect(launches).toEqual([]);
        expect(errors).toEqual([]);
      } finally {
        await save(original.source);
      }
    },
  );
}

test("history remains readable without a scenario and distinguishes a setup error", async ({
  page,
  request,
}) => {
  const original = await (await request.get("/api/project")).json();
  const {
    ids: [id],
  } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const path = "/api/runs/" + id;
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBeFalsy();
  const run = await (await request.get(path)).json();
  Object.assign(run, {
    execution: "error",
    verdict: "inconclusive",
    grades: [],
    attempts: [{ events: [], execution: "error" }],
    error: "Unexpected Vapi transport. Check the Vapi dashboard.",
  });
  const empty = {
    ...original,
    revision: "empty",
    definition: {
      ...original.definition,
      project: "Appointment desk",
      scenarios: [],
      suites: {},
    },
  };
  await page.route("**/api/project", (route) => route.fulfill({ json: empty }));
  await page.route("**/api/runs", (route) =>
    route.fulfill({
      json: [{ ...run, name: run.scenario.name, scenario: run.scenario.id }],
    }),
  );
  await page.route("**" + path, (route) => route.fulfill({ json: run }));
  await page.goto("/#" + id);
  await expect(page.getByRole("banner")).not.toContainText("Appointment desk");
  await expect(
    page.getByRole("main").getByText("Execution error"),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toContainText(
    "Studio rejected the audio connection details",
  );
  await expect(page.getByText(/no reply to evaluate/)).toBeVisible();
  await expect(button(page, "Set up rerun")).toBeDisabled();
  await page.getByLabel("Search workspace").fill("execution error");
  await expect(
    page.getByRole("navigation").getByText("Execution error"),
  ).toBeVisible();
  await button(page, "Set up scenarios").click();
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await expect(button(page, "Create scenario")).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.goForward();
  await expect(button(page, "Create scenario")).toBeVisible();
  await page.unroute("**/api/project");
  await expect(page.getByRole("group", { name: "Setup review" })).toContainText(
    "No scenario selected",
  );
  await expect(button(page, "Run test")).toBeDisabled();
});

test("a Vapi setup error opens the failed attempt and its own receipt", async ({
  page,
  request,
}) => {
  const {
    ids: [id],
  } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const path = "/api/runs/" + id;
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBeFalsy();
  const run = await (await request.get(path)).json();
  run.attempts[0].call_id = "first-call";
  run.attempts.push({ events: [], execution: "error", call_id: "second-call" });
  Object.assign(run, {
    target: "vapi-voice.qa",
    mode: "audio",
    execution: "error",
    verdict: "inconclusive",
    grades: [],
    error:
      "Vapi created the call, but Studio could not start audio. Audio setup timed out. Use Refresh call details before retrying.",
  });
  await page.route("**" + path, (route) => route.fulfill({ json: run }));
  await page.goto("/#" + id);
  const attempt = page.getByRole("combobox", { name: "Attempt" });
  await expect(attempt).toHaveValue("1");
  await expect(page.getByText("second-call")).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("Audio setup timed out");
  await attempt.selectOption("0");
  await expect(page.getByText("first-call")).toBeVisible();
  await expect(page.getByRole("alert")).not.toContainText(
    "Refresh call details",
  );
  await button(page, "View error on attempt 2").click();
  await expect(page.getByText("second-call")).toBeVisible();
  const route = path + "/attempts/2/refresh-call";
  await page.route("**" + route, (r) =>
    r.fulfill({ json: { status: "ended" } }),
  );
  const read = page.waitForRequest("**" + route, { timeout: 3000 });
  await button(page, "Refresh call details").click();
  await read;
});
