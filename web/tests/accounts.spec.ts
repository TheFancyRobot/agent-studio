import { expect, test } from "@playwright/test";
import type { Project } from "../src/types";

const assistant = "vapi.qa." + "a".repeat(24);
const squad = "vapi-squad.qa." + "b".repeat(24);
const newAssistant = "vapi.qa." + "c".repeat(24);
const registered: Project["targets"][string] = {
  account: "vapi.qa",
  mode: "text",
  tools: "external",
  mock_tools: [],
  speech: {},
  version: "fixture",
};

function savedAccount(revision: string, targets: string[], voice = false) {
  return {
    provider: "vapi",
    name: "qa",
    revision,
    checked: "2026-01-01T00:00:00Z",
    targets,
    catalog_loaded: true,
    catalog_count: targets.length,
    voice,
    overridden: false,
  };
}

test("show voice configuration warnings only for saved settings on mobile", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const project: Project = await (await request.get("/api/project")).json();
  let saved: Project["accounts"][number] | undefined;
  let issue = "Configure Caller voice and Reply transcription for vapi.qa.";
  await page.route(/\/api\/project(\?settings=true)?$/, (route) =>
    route.fulfill({
      json: {
        ...project,
        accounts: saved ? [saved] : [],
        targets: saved
          ? {
              ...project.targets,
              [assistant]: {
                ...registered,
                kind: "assistant",
                label: "Reception",
              },
            }
          : project.targets,
        settings_issues: saved?.voice ? [issue] : [],
      },
    }),
  );
  await page.route("**/api/accounts", async (route) => {
    const data = route.request().postDataJSON();
    expect(data).toEqual({
      provider: "vapi",
      name: "qa",
      key: saved ? "" : "fictional-key",
      revision: saved?.revision ?? "",
      voice: !saved,
    });
    saved = savedAccount(saved ? "2" : "1", [assistant], data.voice);
    await route.fulfill({ json: saved });
  });

  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const account = page.getByRole("region", { name: "Provider accounts" });
  const voice = account.getByRole("checkbox", { name: /Enable voice calls/ });
  const warning = page.getByRole("status", { name: "Configuration warnings" });
  await page.goto("/");
  await button("Settings").click();
  await button("Add account").click();
  await account.getByLabel("Profile name").fill("qa");
  await account.getByLabel("Private API key").fill("fictional-key");
  await voice.check();
  await expect(warning).toBeHidden();
  await button("Verify and save").click();
  await expect(account.getByText("1 target discovered")).toBeVisible();
  await expect(warning).toContainText(issue);
  await expect(warning).toBeInViewport({ ratio: 1 });
  await button("Preferences").click();
  await expect(warning).toContainText(issue);
  await button("Back to workspace").click();

  // A dependency changed outside this page. Reopening must refresh the check.
  issue = "Configure Reply transcription for vapi.qa.";
  await button("Settings").click();
  await expect(warning).toContainText(issue);
  await account.getByRole("button", { name: "Manage" }).click();
  await expect(voice).toBeChecked();
  await voice.uncheck();
  await button("Verify and save").scrollIntoViewIfNeeded();
  await expect(warning).toContainText(issue);
  await expect(warning).toBeInViewport({ ratio: 1 });
  expect((await warning.boundingBox())!.y).toBeLessThan(
    page.viewportSize()!.height / 3,
  );
  await button("Verify and save").click();
  await expect(warning).toBeHidden();
  await expect(account.getByText("1 target discovered")).toBeVisible();
});

for (const theme of ["Dark", "Light"]) {
  test(
    "connect and choose discovered provider targets in " + theme,
    async ({ page }) => {
      if (theme === "Dark")
        await page.setViewportSize({ width: 390, height: 844 });
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const account = page.getByRole("region", { name: "Provider accounts" });
      const catalog: Project["targets"] = {
        [assistant]: {
          ...registered,
          kind: "assistant",
          label: "Scheduling desk",
        },
        [squad]: { ...registered, kind: "squad", label: "Support team" },
      };
      let saved: Project["accounts"][number] | undefined;
      await page.route(/\/api\/project(\?settings=true)?$/, async (route) => {
        const response = await route.fetch();
        const project: Project = await response.json();
        await route.fulfill({
          response,
          json: {
            ...project,
            accounts: saved ? [saved] : [],
            targets: saved
              ? { ...project.targets, ...catalog }
              : project.targets,
          },
        });
      });
      await page.route("**/api/accounts**", async (route) => {
        const data = route.request().postDataJSON();
        const path = new URL(route.request().url()).pathname;
        const ref = {
          provider: "vapi",
          name: "qa",
          revision: saved?.revision ?? "",
        };
        if (path.endsWith("/remove")) {
          expect(data).toEqual({ ...ref, revision: "3" });
          saved = undefined;
          await route.fulfill({ json: { removed: true } });
          return;
        }
        if (path.endsWith("/refresh")) {
          expect(data).toEqual({ ...ref, revision: "2" });
          catalog[newAssistant] = {
            ...registered,
            kind: "assistant",
            label: "New assistant",
          };
        } else {
          expect(path).toBe("/api/accounts");
          expect(data).toEqual({
            ...ref,
            voice: false,
            key: saved ? "" : "fictional-key",
          });
        }
        saved = savedAccount(
          String(Number(ref.revision) + 1),
          Object.keys(catalog),
        );
        await route.fulfill({ json: saved });
      });
      await page.route("**/api/runs", async (route) => {
        if (route.request().method() !== "POST") return route.continue();
        expect(route.request().postDataJSON().target).toBe(squad);
        await route.fulfill({
          status: 422,
          json: { detail: "Stopped before provider execution" },
        });
      });
      await page.goto("/");
      await button("Settings").click();
      await button("Preferences").click();
      await button(theme).click();
      await button("Integrations").click();
      await button("Add account").press("Enter");
      await expect(
        page.getByRole("combobox", { name: "Provider", exact: true }),
      ).toBeFocused();
      await page.getByLabel("Profile name").fill("qa");
      const key = account.getByLabel("Private API key");
      await expect(key).toHaveAttribute("type", "password");
      await expect(
        account.getByLabel(/(organization|assistant|squad|agent) ID/i),
      ).toHaveCount(0);
      await key.fill("fictional-key");
      await page.screenshot({
        path: "test-results/accounts-" + theme + ".png",
      });
      expect(
        await page
          .getByRole("dialog")
          .evaluate((e) => e.scrollWidth <= e.clientWidth),
      ).toBe(true);
      await button("Verify and save").click();
      await expect(account.getByText("2 targets discovered")).toBeVisible();
      await account.getByRole("button", { name: "Manage" }).click();
      await expect(key).toHaveValue("");
      const updatedAccount = page.waitForResponse(
        async (response) =>
          /\/api\/project(\?settings=true)?$/.test(response.url()) &&
          response.ok() &&
          (await response.json()).accounts[0]?.revision === "2",
      );
      await button("Verify and save").click();
      await updatedAccount;
      await expect(key).toHaveCount(0);
      expect(
        await page.evaluate(() => JSON.stringify(localStorage)),
      ).not.toContain("fictional-key");

      await button("Back to workspace").click();
      const target = page.getByRole("combobox", {
        name: "Target",
        exact: true,
      });
      await target.selectOption({
        label: "vapi.qa · Scheduling desk · Assistant · Chat",
      });
      await expect(target).toHaveValue(assistant);
      await target.selectOption({
        label: "vapi.qa · Support team · Squad · Chat",
      });
      await expect(target).toHaveValue(squad);
      await button("Refresh targets").click();
      await expect(
        page.getByRole("status").filter({ hasText: "Target list updated." }),
      ).toBeVisible();
      await expect(
        target.getByRole("option", {
          name: "vapi.qa · New assistant · Assistant · Chat",
        }),
      ).toHaveCount(1);
      await expect(target).toHaveValue(squad);
      await button("Run test").click();
      await expect(
        page.getByText("Stopped before provider execution"),
      ).toBeVisible();

      if (theme === "Dark") await button("Toggle navigation").click();
      await page.getByRole("button", { name: /^booking/ }).click();
      const suite = page.getByRole("dialog", { name: "Run suite · booking" });
      await suite.getByLabel("Target override").selectOption(squad);
      await expect(suite.getByText(/Confirm.*Support team/)).toBeVisible();
      const launch = page.waitForRequest(
        (request) =>
          request.url().endsWith("/api/runs") && request.method() === "POST",
      );
      await suite
        .getByRole("button", { name: "Run suite", exact: true })
        .click();
      expect((await launch).postDataJSON()).toMatchObject({
        selection: "booking",
        target: squad,
      });

      await button("Settings").click();
      await expect(account.getByText("3 targets discovered")).toBeVisible();
      await button("Remove vapi.qa").click();
      await expect(button("Cancel")).toBeFocused();
      await button("Cancel").press("Enter");
      await button("Remove vapi.qa").click();
      await button("Remove account").press("Enter");
      await expect(
        page.getByText("Account removed from this workspace."),
      ).toBeVisible();
      await expect(account.getByRole("button", { name: "Manage" })).toHaveCount(
        0,
      );
    },
  );
}

test("keep common speech profiles and reset recording when switching voice targets", async ({
  page,
  request,
}) => {
  const project: Project = await (await request.get("/api/project")).json();
  const assistantVoice = assistant.replace("vapi.", "vapi-voice.");
  const squadVoice = squad.replace("vapi-squad.", "vapi-squad-voice.");
  const profile = (name: string) => ({
    name,
    provider: "fixture",
    model: "",
    voice: "",
  });
  project.accounts = [savedAccount("1", [assistantVoice, squadVoice], true)];
  project.targets[assistantVoice] = {
    ...registered,
    mode: "audio",
    kind: "assistant",
    label: "Scheduling desk",
    speech: {
      tts: [profile("desk-voice"), profile("shared-voice")],
      stt: [profile("desk-stt"), profile("shared-stt")],
    },
  };
  project.targets[squadVoice] = {
    ...registered,
    mode: "audio",
    kind: "squad",
    label: "Support team",
    speech: {
      tts: [profile("squad-voice"), profile("shared-voice")],
      stt: [profile("squad-stt"), profile("shared-stt")],
    },
  };
  await page.route(/\/api\/project(\?settings=true)?$/, (route) =>
    route.fulfill({ json: project }),
  );
  await page.route("**/api/runs", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({
          status: 422,
          json: { detail: "Stopped before provider execution" },
        })
      : route.continue(),
  );

  await page.goto("/");
  const target = page.getByRole("combobox", { name: "Target", exact: true });
  const voice = page.getByLabel("Caller voice");
  const recognition = page.getByLabel("Reply transcription");
  const record = page.getByRole("checkbox", { name: /Save call audio/ });
  await target.selectOption({
    label: "vapi.qa · Scheduling desk · Assistant · Voice",
  });
  await voice.selectOption("shared-voice");
  await recognition.selectOption("shared-stt");
  await record.check();
  await target.selectOption({
    label: "vapi.qa · Support team · Squad · Voice",
  });
  await expect(voice).toHaveValue("shared-voice");
  await expect(recognition).toHaveValue("shared-stt");
  await expect(record).not.toBeChecked();

  const launch = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/api/runs"),
  );
  await page.getByRole("button", { name: "Run test", exact: true }).click();
  expect((await launch).postDataJSON()).toMatchObject({
    target: squadVoice,
    tts: "shared-voice",
    stt: "shared-stt",
    record: false,
  });
});

test("first discovery keeps launch ready and identifies the target in a later review", async ({
  page,
  request,
}) => {
  const project: Project = await (await request.get("/api/project")).json();
  project.accounts = [{ ...savedAccount("1", []), catalog_loaded: false }];
  await page.route("**/api/project", (route) =>
    route.fulfill({ json: project }),
  );
  await page.route("**/api/accounts/refresh", (route) => {
    project.accounts = [savedAccount("2", [assistant])];
    project.targets[assistant] = {
      ...registered,
      kind: "assistant",
      label: "Reception",
    };
    return route.fulfill({ json: project.accounts[0] });
  });

  await page.goto("/");
  await expect(page.getByText("Target list updated.")).toBeVisible();
  const run = page.getByRole("button", { name: "Run test", exact: true });
  await expect(run).toBeEnabled();
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption(assistant);
  await expect(run).toBeEnabled();

  project.integration_revision = "e".repeat(64);
  project.accounts = [savedAccount("3", [assistant])];
  project.targets[assistant].label = "New reception";
  await expect(page.getByRole("group", { name: "Setup review" })).toContainText(
    /Previous.*vapi\.qa · Reception.*Current.*vapi\.qa · New reception/,
  );
  await expect(run).toBeDisabled();
});

test("a delayed poll cannot restore targets removed by a refresh", async ({
  page,
  request,
}) => {
  const project: Project = await (await request.get("/api/project")).json();
  const oldProject = {
    ...project,
    accounts: [savedAccount("1", [assistant])],
    targets: {
      ...project.targets,
      [assistant]: { ...registered, kind: "assistant", label: "Old assistant" },
    },
  };
  const refreshedAccount = savedAccount("2", [newAssistant]);
  const newProject = {
    ...project,
    accounts: [refreshedAccount],
    targets: {
      ...project.targets,
      [newAssistant]: {
        ...registered,
        kind: "assistant",
        label: "New assistant",
      },
    },
  };
  let reads = 0;
  let refreshed = false;
  const oldPollStarted = Promise.withResolvers<void>();
  const releaseOldPoll = Promise.withResolvers<void>();
  const nextPollStarted = Promise.withResolvers<void>();
  const releaseNextPoll = Promise.withResolvers<void>();
  await page.route(/\/api\/project(\?settings=true)?$/, async (route) => {
    ++reads;
    if (reads === 2) {
      oldPollStarted.resolve();
      await releaseOldPoll.promise;
      return route.fulfill({ json: oldProject });
    }
    // Hold the next poll so its fresh response cannot conceal a stale update.
    if (reads === 4) {
      nextPollStarted.resolve();
      await releaseNextPoll.promise;
    }
    return route.fulfill({ json: refreshed ? newProject : oldProject });
  });
  await page.route("**/api/accounts/refresh", (route) => {
    expect(route.request().postDataJSON()).toEqual({
      provider: "vapi",
      name: "qa",
      revision: "1",
    });
    refreshed = true;
    return route.fulfill({ json: refreshedAccount });
  });

  try {
    await page.goto("/");
    const target = page.getByRole("combobox", { name: "Target", exact: true });
    const oldOption = target.getByRole("option", { name: /Old assistant/ });
    const newOption = target.getByRole("option", { name: /New assistant/ });
    await expect(oldOption).toHaveCount(1);
    await oldPollStarted.promise;
    await page.getByRole("button", { name: "Refresh targets" }).click();
    await expect(newOption).toHaveCount(1);
    releaseOldPoll.resolve();
    await nextPollStarted.promise;
    await expect(newOption).toHaveCount(1);
    await expect(oldOption).toHaveCount(0);
  } finally {
    releaseOldPoll.resolve();
    releaseNextPoll.resolve();
  }
});

test("suite overrides include server targets and require audio for interruptions", async ({
  page,
  request,
}) => {
  const project: Project = await (await request.get("/api/project")).json();
  project.accounts = [];
  project.definition.scenarios[0].interrupt = { turn: 2, after_ms: 100 };
  project.targets["vapi.qa"] = { ...registered, account: undefined };
  project.targets["vapi-voice.qa"] = {
    ...registered,
    account: undefined,
    mode: "audio",
    speech: {
      tts: [{ name: "qa-voice", provider: "fixture", model: "", voice: "" }],
    },
  };
  await page.route(/\/api\/project(\?settings=true)?$/, (route) =>
    route.fulfill({ json: project }),
  );
  await page.goto("/");
  await page.getByRole("button", { name: /^booking/ }).click();
  const suite = page.getByRole("dialog", { name: "Run suite · booking" });
  const target = suite.getByLabel("Target override");
  const run = suite.getByRole("button", { name: "Run suite", exact: true });
  await target.selectOption("vapi.qa");
  await expect(run).toBeDisabled();
  await expect(
    suite.getByText(/Select an audio target with caller synthesis/),
  ).toBeVisible();
  await target.selectOption("vapi-voice.qa");
  await expect(run).toBeEnabled();
});

for (const update of ["account save", "poll"] as const) {
  test(`an old refresh cannot overwrite a newer ${update}`, async ({
    page,
    request,
  }) => {
    const project: Project = await (await request.get("/api/project")).json();
    const original = savedAccount("1", [assistant]);
    const refreshed = savedAccount("2", [assistant]);
    const secondAccount = {
      ...savedAccount("1", [newAssistant]),
      name: "backup",
    };
    const oldProject = {
      ...project,
      accounts: [original],
      targets: {
        ...project.targets,
        [assistant]: {
          ...registered,
          kind: "assistant",
          label: "First assistant",
        },
      },
    };
    const refreshedProject = { ...oldProject, accounts: [refreshed] };
    const savedProject = {
      ...refreshedProject,
      accounts: [refreshed, secondAccount],
      targets: {
        ...oldProject.targets,
        [newAssistant]: {
          ...registered,
          account: "vapi.backup",
          kind: "assistant",
          label: "Backup assistant",
        },
      },
    };
    const pollStarted = Promise.withResolvers<void>();
    const releasePoll = Promise.withResolvers<void>();
    const refreshRead = Promise.withResolvers<void>();
    const releaseRefresh = Promise.withResolvers<void>();
    let reads = 0;
    let refreshing = false;
    let saved = false;
    await page.route(/\/api\/project(\?settings=true)?$/, async (route) => {
      if (++reads === 2) {
        pollStarted.resolve();
        await releasePoll.promise;
        return route.fulfill({ json: oldProject });
      }
      if (refreshing) {
        refreshing = false;
        refreshRead.resolve();
        await releaseRefresh.promise;
        return route.fulfill({ json: refreshedProject });
      }
      return route.fulfill({ json: saved ? savedProject : oldProject });
    });
    await page.route("**/api/accounts/refresh", (route) => {
      refreshing = true;
      return route.fulfill({ json: refreshed });
    });
    await page.route("**/api/accounts", (route) => {
      expect(route.request().postDataJSON().name).toBe("backup");
      saved = true;
      return route.fulfill({ json: secondAccount });
    });
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    const backup = page
      .getByRole("combobox", { name: "Target", exact: true })
      .getByRole("option", { name: /Backup assistant/ });
    try {
      await page.goto("/");
      await pollStarted.promise;
      await button("Refresh targets").click();
      await refreshRead.promise;
      if (update === "account save") {
        await button("Settings").click();
        await button("Add account").click();
        await page.getByLabel("Profile name").fill("backup");
        await page.getByLabel("Private API key").fill("fictional-backup-key");
        await button("Verify and save").click();
        await expect(
          page.getByText("vapi.backup", { exact: true }),
        ).toBeVisible();
        await button("Back to workspace").click();
      } else {
        saved = true;
        releasePoll.resolve();
      }
      await expect(backup).toHaveCount(1);
      releaseRefresh.resolve();
      await expect(page.getByText("Target list updated.")).toBeVisible();
      expect(await backup.count()).toBe(1);
    } finally {
      releaseRefresh.resolve();
      releasePoll.resolve();
    }
  });
}
