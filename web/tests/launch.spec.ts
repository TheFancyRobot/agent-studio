import { expect, test, type Page } from "@playwright/test";
import type { Project } from "../src/types";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

for (const accepted of [true, false]) {
  test(
    "recover one request lost " +
      (accepted ? "after" : "before") +
      " acceptance",
    async ({ page, request }) => {
      const bodies: unknown[] = [];
      const change = "retry-" + crypto.randomUUID();
      let ids: string[] = [];
      await page.route("**/api/runs", async (route) => {
        if (route.request().method() !== "POST") return route.continue();
        bodies.push(route.request().postDataJSON());
        if (!accepted && bodies.length === 1) return route.abort();
        const response = await route.fetch();
        const reply = await response.json();
        if (bodies.length === 1) {
          ids = reply.ids;
          return route.abort();
        }
        if (accepted) expect(reply.ids).toEqual(ids);
        ids = reply.ids;
        return route.fulfill({ response });
      });
      await page.goto("/");
      await page.getByLabel("Change reference").fill(change);
      if (accepted)
        await page.getByRole("button", { name: /^booking/ }).click();
      const scope = accepted
        ? page.getByRole("dialog")
        : page.getByRole("main");
      await scope.getByText("Agent version (optional)").click();
      await scope.getByLabel("Deployment label").fill("qa-2");
      await button(page, accepted ? "Run suite" : "Run test").click();
      await expect(page.getByText(/Launch unconfirmed/)).toBeVisible();
      if (!accepted) {
        await page.setViewportSize({ width: 375, height: 740 });
        await page.emulateMedia({ colorScheme: "dark" });
        await page.screenshot({ path: "test-results/launch-recovery.png" });
      }
      await expect(button(page, "Run test")).toBeDisabled();
      await page.getByLabel("Change reference").fill("a-different-edit");
      if (!accepted) {
        await button(page, "Check status").click();
        await expect(page.getByText(/No matching launch/)).toBeVisible();
        expect(bodies).toHaveLength(1);
      }
      await button(page, "Retry same request").press("Enter");
      await expect(page).toHaveURL(/#[a-f0-9]{32}$/);
      expect(bodies).toHaveLength(2);
      expect(bodies[1]).toEqual(bodies[0]);
      expect(bodies[1]).toMatchObject({ change, deployment: "qa-2" });
      expect(ids).toHaveLength(accepted ? 2 : 1);
      expect(page.url()).toContain(ids[0]);
      const rows = await (
        await request.get("/api/runs?change=" + change)
      ).json();
      expect(rows.map((r: { id: string }) => r.id).sort()).toEqual(ids.sort());
    },
  );
}

test("a status check after reload never launches a second test", async ({
  page,
}) => {
  let posts = 0,
    id = "";
  await page.route("**/api/runs", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    posts++;
    id = (await (await route.fetch()).json()).ids[0];
    return route.abort();
  });
  await page.goto("/");
  await page.getByLabel("Change reference").fill("keep-out-of-storage");
  await button(page, "Run test").click();
  await expect(button(page, "Check status")).toBeVisible();
  expect(
    await page.evaluate(() => JSON.stringify(sessionStorage)),
  ).not.toContain("keep-out-of-storage");
  await page.reload();
  await button(page, "Check status").click();
  await expect(page).toHaveURL(new RegExp(id + "$"));
  expect(posts).toBe(1);
});

test("abandoning an uncertain request allows an explicitly new launch", async ({
  page,
}) => {
  const keys: string[] = [];
  await page.route("**/api/runs", (route) => {
    if (route.request().method() !== "POST") return route.continue();
    keys.push(route.request().postDataJSON().key);
    return keys.length === 1 ? route.abort() : route.continue();
  });
  await page.goto("/");
  await button(page, "Run test").click();
  await expect(button(page, "Prepare new launch")).toBeVisible();
  page.once("dialog", (d) => d.accept());
  await button(page, "Prepare new launch").click();
  expect(keys).toHaveLength(1);
  await page.getByLabel("Change reference").fill("new-intent");
  await button(page, "Run test").click();
  await expect(page).toHaveURL(/#[a-f0-9]{32}$/);
  expect(new Set(keys).size).toBe(2);
});

for (const update of [
  "destination",
  "integrations",
  "linked caller",
  "tool policy",
]) {
  test(
    "require review after a background change to " + update,
    async ({ page, request }) => {
      const p: Project = await (await request.get("/api/project")).json();
      if (update === "integrations") {
        p.targets.chat = p.targets.demo;
        p.definition.scenarios[0].target = "chat";
        p.integrations.target = {
          role: "target",
          provider: "https://old.example/v1",
          model: "same-model",
          voice: "",
          revision: "1".repeat(32),
        };
      }
      if (update === "linked caller") {
        const first = p.definition.scenarios[0];
        first.caller_profile = "booking";
        p.resolved_callers = {
          [first.id]: {
            persona: "Resolve the booking question.",
            max_turns: 4,
            caller_profile_revision: "a".repeat(64),
          },
        };
        p.caller = { model: "same-model" };
        p.managed_roles = p.managed_roles.filter((role) => role !== "caller");
        p.integrations.caller = {
          role: "caller",
          provider: "https://old.example/v1",
          model: "same-model",
          voice: "",
          revision: "1".repeat(32),
        };
      }
      const posted: unknown[] = [];
      await page.route("**/api/project", (route) => route.fulfill({ json: p }));
      await page.route("**/api/runs", (route) => {
        if (route.request().method() !== "POST") return route.continue();
        posted.push(route.request().postDataJSON());
        return route.fulfill({
          status: 422,
          json: { detail: "Fixture stopped before execution" },
        });
      });
      await page.goto("/");
      const run = button(page, "Run test");
      await expect(run).toBeEnabled();
      await run.focus();
      if (update === "destination") {
        p.targets.external = { ...p.targets.demo, tools: "external" };
        p.definition.scenarios[0].target = "external";
        p.revision = "b".repeat(64);
      } else if (update === "integrations") {
        p.integrations.target.provider = "https://new.example/v1";
        p.integration_revision = "d".repeat(64);
      } else if (update === "linked caller") {
        p.integrations.caller.provider = "https://new.example/v1";
        p.integration_revision = "c".repeat(64);
      } else {
        p.targets.demo.tools = "external";
        p.integration_revision = "e".repeat(64);
      }
      const notice = page
        .getByRole("alert")
        .filter({ hasText: "Test setup changed" });
      await expect(notice).toBeVisible();
      if (update === "destination")
        await page.screenshot({ path: "test-results/launch-review.png" });
      await expect(run).toBeDisabled();
      await page.keyboard.press("Enter");
      expect(posted).toHaveLength(0);
      await button(page, p.definition.scenarios[0].name).click();
      await expect(run).toBeDisabled();
      if (update !== "integrations" && update !== "linked caller")
        await expect(
          page.getByRole("group", { name: "Setup review" }),
        ).toContainText("external");
      else
        await expect(
          page.getByRole("group", { name: "Setup review" }),
        ).toContainText(/Previous.*old\.example.*Current.*new\.example/);
      if (update !== "tool policy" && update !== "linked caller") {
        await page.route("**/api/project/preview", (route) =>
          route.fulfill({
            json: { source: p.source, diff: "Edited scenario" },
          }),
        );
        await button(page, "Edit").click();
        await page.getByLabel("Name", { exact: true }).fill("Edited scenario");
        await button(page, "Preview").click();
        await button(page, "Save changes").click();
        await expect(page.getByRole("dialog")).toHaveCount(0);
        await expect(run).toBeDisabled();
      }
      await button(page, "Use updated setup").press("Enter");
      await expect(notice).toHaveCount(0);
      expect(posted).toHaveLength(0);
      await run.press("Enter");
      await expect(
        page.getByText("Fixture stopped before execution"),
      ).toBeVisible();
      expect(posted).toEqual([
        expect.objectContaining({
          revision: p.revision,
          integration_revision: p.integration_revision,
          target: p.definition.scenarios[0].target,
        }),
      ]);
      await expect(run).toBeEnabled();
    },
  );
}

test("review the selected voice and default transcription after a refresh", async ({
  page,
  request,
}) => {
  const p: Project = await (await request.get("/api/project")).json();
  const profile = {
    name: "default",
    model: "fixture",
    voice: "",
    provider: "first.example",
  };
  p.targets.demo.speech = {
    tts: [profile, { ...profile, name: "selected", provider: "voice.example" }],
    stt: [{ ...profile, provider: "transcribe.example" }],
  };
  await page.route("**/api/project", (route) => route.fulfill({ json: p }));
  await page.goto("/");
  await page
    .getByRole("combobox", { name: "Caller voice", exact: true })
    .selectOption("selected");
  p.targets.demo.speech.tts![1].provider = "next-voice.example";
  p.targets.demo.speech.stt![0].provider = "next-transcribe.example";
  p.integration_revision = "f".repeat(64);
  const diff = page.getByRole("group", { name: "Setup review" });
  await expect(diff).toContainText(
    /Previous.*voice\.example.*transcribe\.example.*Current.*next-voice\.example.*next-transcribe\.example/,
  );
  await expect(diff).not.toContainText("first.example");
  await expect(button(page, "Run test")).toBeDisabled();
});

test("distinguish matching agent names across accounts and preserve historical identity", async ({
  page,
  request,
}) => {
  const p: Project = await (await request.get("/api/project")).json();
  const keys = [
    "vapi.qa." + "a".repeat(24),
    "vapi.production." + "b".repeat(24),
  ];
  for (const [i, key] of keys.entries()) {
    p.targets[key] = {
      ...p.targets.demo,
      tools: "external",
      account: i ? "vapi.production" : "vapi.qa",
      label: "Booking desk",
      kind: "assistant",
    };
    p.definition.scenarios[i].target = key;
  }
  await page.route("**/api/project", (route) => route.fulfill({ json: p }));
  await page.goto("/");
  const target = page.getByRole("combobox", { name: "Target", exact: true });
  await expect(target.locator("option:checked")).toContainText("vapi.qa");
  await target.selectOption(keys[1]);
  await expect(target.locator("option:checked")).toContainText(
    "vapi.production",
  );
  await page.setViewportSize({ width: 320, height: 680 });
  await expect(
    page.getByText(
      "vapi.production · Booking desk · Assistant · Chat · bbbbbbbb",
      { exact: true },
    ),
  ).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    320,
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: /^booking/ }).click();
  const suite = page.getByRole("dialog");
  await expect(
    suite.getByText(/Reschedule.*vapi.qa.*Booking desk/),
  ).toBeVisible();
  await expect(
    suite.getByText(/Confirm.*vapi.production.*Booking desk/),
  ).toBeVisible();
  await page.screenshot({ path: "test-results/launch-accounts.png" });
  await page.keyboard.press("Escape");
  const {
    ids: [id],
  } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  await expect
    .poll(
      async () => (await (await request.get("/api/runs/" + id)).json()).busy,
    )
    .toBeFalsy();
  const recorded = {
    target: keys[1],
    target_label: "Original name",
    target_account: "vapi.production",
    mode: "text",
  };
  await page.route("**/api/runs", async (route) => {
    const rows = await (await route.fetch()).json();
    Object.assign(
      rows.find((r: { id: string }) => r.id === id),
      recorded,
    );
    await route.fulfill({ json: rows });
  });
  await page.route("**/api/runs/" + id, async (route) =>
    route.fulfill({
      json: { ...(await (await route.fetch()).json()), ...recorded },
    }),
  );
  await page.reload();
  const row = page
    .getByRole("navigation")
    .getByRole("button", { name: /vapi.production.*Original name/ });
  await row.click();
  await expect(
    page.getByRole("main").getByText(/vapi.production.*Original name.*Chat/),
  ).toBeVisible();
});
