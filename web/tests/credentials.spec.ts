import { test, expect, type Page } from "@playwright/test";
import type { Project } from "../src/types";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
function account(name: string, overridden = false) {
  return {
    name,
    provider: "vapi",
    overridden,
    targets: overridden ? [] : ["vapi." + name],
    voice: false,
    checked: "2026-01-01T00:00:00Z",
    catalog_loaded: true,
    catalog_count: 1,
    revision: "a".repeat(32),
  };
}
async function workspace(page: Page) {
  const project: Project = await (
    await page.request.get("/api/project")
  ).json();
  let offline = false;
  await page.route(/\/api\/project(\?settings=true)?$/, (r) =>
    offline ? r.abort() : r.fulfill({ json: project }),
  );
  return {
    project,
    disconnect: () => (offline = true),
    reconnect: () => (offline = false),
  };
}
async function settings(page: Page) {
  await page.goto("/");
  await button(page, "Settings").click();
}

test("reserved profile is explained on the field before sending a credential", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 740 });
  let posts = 0;
  await page.route("**/api/accounts", (r) => {
    posts++;
    return r.fulfill({ status: 422, json: { detail: "Rejected fixture" } });
  });
  await settings(page);
  await button(page, "Add account").click();
  const field = page.getByLabel("Profile name");
  await field.fill("default");
  await page.getByLabel("Private API key").fill("fictional-secret");
  await button(page, "Verify and save").click();
  await expect(field).toBeFocused();
  await expect(field).toHaveAccessibleDescription(/default.*reserved/i);
  await expect(field).toBeInViewport();
  await expect(page.getByRole("dialog")).not.toContainText("fictional-secret");
  expect(posts).toBe(0);
});

test("manage and remove actions identify the account and explain affected tests", async ({
  page,
}) => {
  const { project } = await workspace(page);
  project.accounts = [account("qa"), account("prod", true)];
  project.definition.scenarios[0].target = "vapi.qa";
  await page.route("**/api/accounts/remove", (r) => {
    project.accounts.shift();
    return r.fulfill({ json: { removed: true } });
  });
  await settings(page);
  const manage = button(page, "Manage vapi.qa");
  await manage.click();
  await button(page, "Cancel").click();
  await expect(manage).toBeFocused();
  const overridden = button(page, "Remove vapi.prod");
  await overridden.click();
  await expect(page.getByText(/server connection stays active/i)).toBeVisible();
  await expect(button(page, "Cancel")).toHaveAccessibleDescription(
    /only the inactive saved copy.*server connection stays active/i,
  );
  const confirm = button(page, "Remove account");
  await expect(confirm).toHaveAccessibleDescription(
    /server connection stays active.*provider key remains valid/i,
  );
  await button(page, "Cancel").click();
  await expect(overridden).toBeFocused();
  await button(page, "Remove vapi.qa").click();
  const form = page.getByRole("region", { name: "Provider accounts" });
  await expect(form).toContainText(project.definition.scenarios[0].name);
  await expect(form).toContainText("booking");
  await expect(button(page, "Cancel")).toBeFocused();
  await expect(button(page, "Cancel")).toHaveAccessibleDescription(
    /targets unavailable.*Affected scenario defaults: 1\. Affected suites: 1\./,
  );
  await page.keyboard.press("Tab");
  await expect(confirm).toBeFocused();
  await expect(confirm).toHaveAccessibleDescription(
    /Affected scenario defaults: 1\. Affected suites: 1\..*provider key remains valid/,
  );
  await confirm.press("Enter");
  await expect(overridden).toBeFocused();
  await overridden.press("Enter");
  await button(page, "Remove account").press("Enter");
  await expect(button(page, "Add account")).toBeFocused();
});

for (const op of ["add", "replace", "remove"]) {
  test("retry only the read after account " + op, async ({ page }) => {
    const lab = await workspace(page);
    lab.project.accounts = op === "add" ? [] : [account("qa")];
    const remove = button(page, "Remove vapi.qa");
    let writes = 0;
    await page.route(/\/api\/accounts(\/remove)?$/, (r) => {
      writes++;
      lab.project.accounts = op === "remove" ? [] : [account("qa")];
      lab.disconnect();
      return r.fulfill({ json: lab.project.accounts[0] ?? { removed: true } });
    });
    await settings(page);
    const enabledColor =
      op === "replace"
        ? await remove.evaluate((el) => getComputedStyle(el).color)
        : undefined;
    await button(
      page,
      op === "add"
        ? "Add account"
        : (op === "remove" ? "Remove" : "Manage") + " vapi.qa",
    ).click();
    if (op === "add") await page.getByLabel("Profile name").fill("qa");
    if (op !== "remove")
      await page.getByLabel("Private API key").fill("fictional");
    await button(
      page,
      op === "remove" ? "Remove account" : "Verify and save",
    ).click();
    const retry = button(page, "Refresh status");
    await expect(retry).toBeFocused();
    await expect(page.getByText(/couldn’t refresh/i)).toBeVisible();
    await expect(button(page, "Add account")).toBeDisabled();
    if (enabledColor) {
      await expect(remove).toBeDisabled();
      await expect(remove).not.toHaveCSS("color", enabledColor);
      const manage = button(page, "Manage vapi.qa");
      await expect(manage).toBeDisabled();
      await expect(remove).toHaveCSS(
        "color",
        await manage.evaluate((el) => getComputedStyle(el).color),
      );
    }
    lab.reconnect();
    await retry.click();
    await expect(retry).toHaveCount(0);
    if (enabledColor) await expect(remove).toHaveCSS("color", enabledColor);
    await expect(button(page, "Manage vapi.qa")).toHaveCount(
      op === "remove" ? 0 : 1,
    );
    expect(writes).toBe(1);
  });
}

test("one draft at a time, including preset keys and switching providers", async ({
  page,
}) => {
  await settings(page);
  const section = page.getByRole("region", {
    name: "Simulated caller inference key",
  });
  await section.getByRole("button", { name: "Add key" }).click();
  const key = section.getByLabel(/New simulated caller API key/);
  await key.fill("temporary-secret");
  await button(page, "Add account").click();
  await button(page, "Stay").click();
  await expect(key).toBeFocused();
  await expect(key).toHaveValue("temporary-secret");
  await button(page, "Add account").click();
  await button(page, "Discard changes").click();
  await expect(key).toHaveCount(0);
  const secret = page.getByLabel("Private API key");
  await secret.fill("temporary-secret");
  await page
    .getByRole("combobox", { name: "Provider", exact: true })
    .selectOption("retell");
  await expect(secret).toHaveValue("");
  await button(page, "Configure Judge").click();
  await button(page, "Discard changes").click();
  await expect(secret).toHaveCount(0);
  await page.getByLabel("Model ID").fill("unsaved");
  await page.keyboard.press("Escape");
  await button(page, "Stay").click();
  await expect(page.getByLabel("Model ID")).toHaveValue("unsaved");
  await button(page, "Security").click();
  await button(page, "Discard changes").click();
  await expect(
    page.getByText("Workspace storage", { exact: true }),
  ).toBeVisible();
});

test("a saved voice account links directly to its missing transcription role", async ({
  page,
}) => {
  const { project: p } = await workspace(page);
  p.accounts = [{ ...account("qa"), voice: true }];
  p.targets["vapi.qa"] = {
    version: "v1",
    tools: "external",
    mock_tools: [],
    mode: "text",
    speech: {},
  };
  p.managed_roles = ["tts"];
  p.settings_issues = [
    "Voice calls unavailable for vapi.qa. Configure Reply transcription under Integrations → Speech.",
  ];
  await settings(page);
  const accounts = page.getByRole("region", { name: "Provider accounts" });
  await expect(accounts).toContainText("Chat available");
  await expect(accounts).toContainText("Voice unavailable");
  await accounts
    .getByRole("button", { name: "Configure Reply transcription" })
    .click();
  await expect(
    page.getByRole("combobox", { name: "Provider", exact: true }),
  ).toBeFocused();
});

test("plaintext cleanup lists only stored records including a keyless integration", async ({
  page,
}) => {
  const { project: p } = await workspace(page);
  p.encrypted = false;
  p.unlock_mode = "plaintext";
  p.integrations.judge = {
    role: "judge",
    provider: "ollama",
    model: "local",
    voice: "",
    revision: "saved",
  };
  await page.route("**/api/integrations/remove", (r) => {
    delete p.integrations.judge;
    return r.fulfill({ json: { removed: true } });
  });
  await page.route("**/api/settings/plaintext", (r) => {
    p.credentials_enabled = false;
    return r.fulfill({ json: { enabled: false } });
  });
  await settings(page);
  await button(page, "Security").click();
  const toggle = page.getByRole("checkbox", {
    name: "Allow plaintext credential storage",
  });
  await expect(toggle).toBeDisabled();
  const inventory = page.getByRole("list", { name: "Saved records" });
  await expect(inventory.getByRole("listitem")).toHaveCount(1);
  await inventory.getByRole("button", { name: /Judge/ }).click();
  await button(page, "Remove").click();
  await button(page, "Confirm removal").click();
  await button(page, "Security").click();
  await expect(toggle).toBeEnabled();
  await toggle.click();
  await expect(toggle).not.toBeChecked();
});

test("server-managed caller separates the active preset from inactive local settings", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 740 });
  const { project: p } = await workspace(page);
  p.managed_roles = ["caller", "target"];
  p.targets.chat = {
    version: JSON.stringify({
      host: "chat.example.test",
      model: "chat-model",
      temperature: 0,
    }),
    tools: "none",
    mock_tools: [],
    mode: "text",
    speech: {},
  };
  p.settings_issues = [];
  p.integrations.caller = {
    role: "caller",
    provider: "ollama",
    model: "old-model",
    voice: "",
    revision: "saved",
  };
  p.inference_keys.caller = {
    provider: "openai",
    model: "server-model",
    active: true,
    saved_provider: "openai",
    revision: "current",
  };
  await settings(page);
  const action = button(page, "Remove inactive settings for Simulated caller");
  await expect(
    page.getByText("Managed by server · chat.example.test · chat-model"),
  ).toBeVisible();
  await action.scrollIntoViewIfNeeded();
  await expect(
    page.getByText(/Managed by server.*openai.*server-model/),
  ).toBeInViewport();
  await expect(
    page.getByText(/Inactive saved settings.*ollama.*old-model/),
  ).toBeInViewport();
  await page.screenshot({ path: "test-results/inactive-caller.png" });
  await action.press("Enter");
  await expect(button(page, "Cancel")).toBeFocused();
  await button(page, "Cancel").press("Enter");
  await expect(action).toBeFocused();
  await button(page, "Security").click();
  await expect(page.getByText(/startup passphrase/i)).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /plaintext/ })).toHaveCount(
    0,
  );
});

test("an audio target can still need a key and local transcription setup", async ({
  page,
}) => {
  const { project: p } = await workspace(page);
  p.accounts = [{ ...account("qa"), voice: true, targets: ["vapi-voice.qa"] }];
  p.inference_keys["tts.aura"] = {
    active: false,
    provider: "deepgram",
    model: "test",
    revision: "",
  };
  p.transcription_setup = [{ port: 10300, action: "install" }];
  p.targets["vapi-voice.qa"] = {
    mode: "audio",
    tools: "external",
    mock_tools: [],
    version: "test",
    speech: {
      tts: [
        { name: "aura", provider: "deepgram", model: "test", voice: "test" },
      ],
      stt: [
        {
          name: "default",
          provider: "wyoming://127.0.0.1:10300",
          model: "",
          voice: "",
        },
      ],
    },
  };
  await settings(page);
  const row = page.getByRole("group", { name: "vapi.qa" });
  await expect(row).toContainText("Default voice setup incomplete");
  await row.getByRole("button", { name: /Add key for Caller voice/ }).click();
  await expect(page.getByLabel("New API key for aura")).toBeFocused();
  await button(page, "Cancel").click();
  await row
    .getByRole("button", { name: "Review local transcription setup" })
    .click();
  await expect(
    page.getByText("Use Faster Whisper on port 10300?"),
  ).toBeFocused();
  await button(page, "Back to workspace").click();
  p.transcription_setup = [];
  await settings(page);
  await expect(
    row.getByRole("link", { name: "Check Wyoming transcription" }),
  ).toHaveAttribute("href", /#use-local-wyoming-services$/);
  await button(page, "Back to workspace").click();
  p.targets["vapi-voice.qa"].speech.stt![0].provider = "apple";
  p.speech_issue = "Apple recognition unavailable.";
  await settings(page);
  const help = row.getByRole("link", {
    name: "Troubleshoot Apple recognition",
  });
  await expect(row).toBeVisible();
  await expect(help).toHaveCount(0);
  p.targets["vapi-voice.qa"].speech.stt![0].launch_issue = p.speech_issue;
  await settings(page);
  await expect(help).toHaveAttribute(
    "href",
    /#helper-cache-and-troubleshooting$/,
  );
});

test("saving a missing suite key preserves the draft until explicit review", async ({
  page,
}) => {
  const { project: p } = await workspace(page);
  test.skip(!p.targets.websocket, "Requires voice extra");
  await page.route("**/api/inference-keys", (r) => {
    expect(r.request().postDataJSON().role).toBe("tts.aura");
    p.integration_revision = "b".repeat(64);
    const key = p.inference_keys["tts.aura"];
    Object.assign(key, {
      active: true,
      saved_provider: key.provider,
      revision: "saved",
    });
    p.settings_issues = [];
    return r.fulfill({ json: key });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /^booking/ }).click();
  const suite = page.getByRole("dialog", { name: /Run suite/ });
  const target = suite.getByLabel("Target override");
  const voice = suite.getByRole("combobox", {
    name: "Caller voice",
    exact: true,
  });
  await target.selectOption("websocket");
  await voice.selectOption("aura");
  await suite.getByLabel("Change reference").fill("keep-me");
  await suite.getByText("Agent version (optional)").press("Enter");
  await suite.getByLabel("Deployment label").fill("suite-version");
  await suite
    .getByRole("button", { name: /Add key in Settings/ })
    .press("Enter");
  await page.getByLabel("New API key for aura").fill("fixture-only");
  await button(page, "Save key").click();
  await button(page, "Back to workspace").click();
  await expect(target).toHaveValue("websocket");
  await expect(voice).toHaveValue("aura");
  await expect(suite.getByLabel("Change reference")).toHaveValue("keep-me");
  await expect(suite.getByLabel("Deployment label")).toHaveValue(
    "suite-version",
  );
  const run = suite.getByRole("button", { name: "Run suite", exact: true });
  await expect(run).toBeDisabled();
  await suite.getByRole("button", { name: "Use updated setup" }).click();
  await expect(run).toBeEnabled();
});

test("a late Settings read cannot replace a newer account list", async ({
  page,
}) => {
  const { project } = await workspace(page);
  let pending = false;
  const release = Promise.withResolvers<void>();
  await page.route("**/api/accounts", (route) => {
    pending = true;
    return route.fulfill({ json: account("qa") });
  });
  await page.route("**/api/project?settings=true", async (route) => {
    if (!pending) return route.fallback();
    project.accounts = [account("qa"), account("second")];
    await release.promise;
    return route.fulfill({ json: { ...project, accounts: [account("qa")] } });
  });
  await settings(page);
  await button(page, "Add account").click();
  await page.getByLabel("Profile name").fill("qa");
  await page.getByLabel("Private API key").fill("fake");
  await button(page, "Verify and save").click();
  const newer = button(page, "Manage vapi.second");
  try {
    await expect(newer).toBeDisabled();
  } finally {
    release.resolve();
  }
  await expect(button(page, "Add account")).toBeEnabled();
  await expect(newer).toBeEnabled({ timeout: 750 });
});

for (const colorScheme of ["dark", "light"] as const) {
  test(
    "control the terminal keychain offer in " + colorScheme,
    async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 375, height: 740 });
      const { project: p } = await workspace(page);
      p.unlock_mode = "passphrase";
      p.keychain_prompt = true;
      const writes: boolean[] = [];
      await page.route("**/api/settings/keychain-prompt", (route) => {
        const { enabled } = route.request().postDataJSON();
        expect(route.request().postDataJSON()).toEqual({
          enabled: expect.any(Boolean),
        });
        writes.push(enabled);
        p.keychain_prompt = enabled;
        return route.fulfill({ json: { enabled } });
      });
      const toggle = page.getByRole("checkbox", {
        name: /Ask to save this workspace/,
      });
      const steps = page.getByRole("list").filter({
        hasText: "Opening workspace at",
      });
      await settings(page);
      await button(page, "Security").press("Enter");
      await expect(steps).toContainText("current passphrase");
      await expect(steps).toContainText("Never paste a JSON path into a shell");
      await expect(
        steps.getByText("agent-studio set-passphrase .", { exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("link", { name: "back up the recovery key" }),
      ).toHaveAttribute("href", /#back-up-and-recover$/);
      await expect(steps).toContainText("including all quotes");
      await expect(toggle).toBeChecked();
      await expect(toggle).toHaveAccessibleDescription(/Only the terminal/);
      await expect(toggle).toHaveAccessibleDescription(/automatic unlock/);
      await toggle.press("Space");
      await expect(toggle).not.toBeChecked();
      await expect(toggle).toBeFocused();
      await page.screenshot({
        path: "test-results/keychain-" + colorScheme + ".png",
      });
      await page.reload();
      await button(page, "Settings").click();
      await button(page, "Security").click();
      await expect(toggle).not.toBeChecked();
      await toggle.click();
      await expect(toggle).toBeChecked();
      expect(writes).toEqual([false, true]);
      await button(page, "Back to workspace").click();
      p.keychain_prompt = null;
      await settings(page);
      await button(page, "Security").click();
      await expect(toggle).toBeDisabled();
      await expect(toggle).not.toBeChecked();
      await expect(toggle).toHaveAccessibleDescription(
        /STUDIO_KEYCHAIN_PROMPT/,
      );
      await button(page, "Back to workspace").click();
      p.unlock_mode = "keyring";
      await settings(page);
      await button(page, "Security").click();
      await expect(toggle).toHaveCount(0);
      await expect(steps).toContainText("same OS account");
      await button(page, "Back to workspace").click();
      p.unlock_mode = "file";
      await settings(page);
      await button(page, "Security").click();
      await expect(steps).toContainText("STUDIO_KEY_FILE");
    },
  );
}

for (const theme of ["light", "dark"] as const) {
  test(
    "opt into Retell voice with a saved key in " + theme,
    async ({ page }) => {
      await page.emulateMedia({ colorScheme: theme });
      await page.setViewportSize({
        width: theme === "light" ? 1100 : 360,
        height: 800,
      });
      const { project } = await workspace(page);
      const saved = {
        ...account("qa"),
        provider: "retell",
        targets: [] as string[],
        catalog_count: 0,
      };
      project.accounts = [saved];
      let writes = 0;
      await page.route("**/api/accounts", (r) => {
        const body = r.request().postDataJSON();
        expect(body).toEqual({
          provider: "retell",
          name: "qa",
          key: "",
          revision: saved.revision,
          voice: true,
        });
        saved.voice = true;
        saved.catalog_count = 1;
        saved.targets = ["retell-voice.qa.0123456789abcdef01234567"];
        project.targets[saved.targets[0]] = {
          version: "fixture",
          mode: "audio",
          tools: "external",
          mock_tools: [],
          speech: {},
          label: "Studio demo",
          kind: "agent",
          account: "retell.qa",
        };
        writes++;
        return r.fulfill({ json: saved });
      });
      await settings(page);
      await button(page, "Manage retell.qa").press("Enter");
      const secret = page.getByLabel("Private API key");
      await expect(secret).toHaveValue("");
      await secret.press("Tab");
      const check = page.getByRole("checkbox", {
        name: /Enable voice calls.*agent tools/,
      });
      await expect(check).toBeFocused();
      await expect(check).not.toBeChecked();
      await check.press("Space");
      expect(writes).toBe(0);
      await expect(check).toBeChecked();
      await expect(
        page.getByRole("region", { name: "Provider accounts" }),
      ).toContainText("without starting a session");
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBeTruthy();
      await page.screenshot({
        path: "test-results/retell-opt-in-" + theme + ".png",
      });
      await button(page, "Verify and save").press("Enter");
      await expect(
        page.getByText(/No chat targets · Voice targets available/),
      ).toBeVisible();
      expect(writes).toBe(1);
      await button(page, "Manage retell.qa").press("Enter");
      await expect(check).toBeChecked();
      await expect(secret).toHaveValue("");
    },
  );
}
