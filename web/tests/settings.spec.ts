import { expect, test } from "@playwright/test";

test("typing, replacing and cancelling a draft key never request a model list", async ({
  page,
}) => {
  const requests: unknown[] = [];
  await page.route("**/api/integrations/models", (route) => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({
      json: { status: "available", models: [{ id: "one", name: "one" }] },
    });
  });
  await page.clock.install();
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Settings").click();
  await button("Configure Judge").click();
  const provider = page.getByRole("combobox", { name: "Provider" });
  await provider.selectOption("openai");
  const key = page.getByLabel("API key", { exact: true });
  await key.fill("fake");
  await page.clock.runFor(700);
  await key.fill("fake-credential");
  await page.clock.runFor(700);
  expect(requests).toEqual([]);
  await expect(key).toHaveAccessibleDescription(/Load models.*OpenAI/);
  await button("Load models").press("Enter");
  const model = page.getByRole("combobox", { name: "Model", exact: true });
  await model.click();
  await page.getByRole("option", { name: "one", exact: true }).click();
  await key.fill("other-key");
  await page.clock.runFor(700);
  await expect(model).toHaveCount(0);
  await expect(page.getByLabel("Model ID")).toHaveValue("one");
  await button("Cancel").click();
  await page.clock.runFor(700);
  await button("Configure Judge").click();
  await provider.selectOption("azure");
  await expect(key).toHaveValue("");
  await page.getByLabel("Resource name").fill("test");
  await key.fill("another-key");
  await page.getByLabel("Deployment name").fill("example");
  await expect(button("Load models")).toHaveCount(0);
  await page.clock.runFor(700);
  expect(requests).toEqual([
    {
      role: "judge",
      provider: "openai",
      key: "fake-credential",
      use_saved_key: false,
      revision: "",
    },
  ]);
});

test("speech model listing and retry each need an explicit request", async ({
  page,
}) => {
  await page.route(/\/api\/project(\?settings=true)?$/, async (route) => {
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: { ...(await response.json()), managed_roles: [] },
    });
  });
  let count = 0;
  await page.route("**/api/integrations/models", (route) => {
    expect(route.request().postDataJSON()).toMatchObject({
      role: "tts",
      provider: "deepgram",
      key: "speech-key",
    });
    if (++count === 1)
      return route.fulfill({
        status: 422,
        json: { detail: "Lookup unavailable" },
      });
    return route.fulfill({
      json: { status: "available", models: [{ id: "voice", name: "voice" }] },
    });
  });
  await page.clock.install();
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Settings").click();
  await button("Configure Caller voice").click();
  await page
    .getByRole("combobox", { name: "Provider" })
    .selectOption("deepgram");
  await page.getByLabel("API key", { exact: true }).fill("speech-key");
  await page.clock.runFor(700);
  expect(count).toBe(0);
  await button("Load models").click();
  await expect(page.getByText("Lookup unavailable")).toBeVisible();
  await page.getByLabel("Model ID").fill("manual");
  await page.clock.runFor(700);
  expect(count).toBe(1);
  await button("Retry model list").click();
  await page.getByRole("combobox", { name: "Model", exact: true }).click();
  await page.getByRole("option", { name: "voice", exact: true }).click();
  expect(count).toBe(2);
});

for (const [colorScheme, endpoint] of [
  ["dark", "http://10.0.0.42:8011/v1"],
  ["light", "https://models.example.test/inference/v1"],
] as const) {
  test(
    "configure and remove a custom model without a restart in " + colorScheme,
    async ({ page, request }) => {
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 800 });
      await page.emulateMedia({ colorScheme });
      await page.clock.install();
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
      let lookups = 0;
      await page.route("**/api/integrations/models", (route) => {
        lookups++;
        const body = route.request().postDataJSON();
        if (body.provider === endpoint) {
          expect(body.role).toBe("judge");
          return route.fulfill({
            json: {
              status: "available",
              models: [
                { id: "fixture:model", name: "Fixture model" },
                ...Array.from({ length: 13 }, (_, i) => ({
                  id: `other-${i}`,
                  name: `Other ${i}`,
                })),
              ],
            },
          });
        }
        return route.fulfill({ json: { status: "unsupported", models: [] } });
      });
      await page.goto("/");
      await button("Settings").press("Enter");
      const panel = page.getByRole("dialog", { name: "Settings" });
      await expect(
        panel.getByRole("heading", { name: "Integrations" }),
      ).toBeVisible();
      await page.screenshot({
        path: "test-results/integrations-" + colorScheme + ".png",
      });
      await button("Configure Judge").press("Enter");
      const provider = panel.getByRole("combobox", {
        name: "Provider",
        exact: true,
      });
      await expect(provider).toBeFocused();
      await provider.selectOption("gemini");
      await panel.getByLabel("API key", { exact: true }).fill("old-key");
      await provider.selectOption({ label: "OpenAI-compatible endpoint" });
      const url = panel.getByLabel("Base URL");
      await expect(url).toHaveAccessibleDescription(
        "HTTP sends API keys and test data without transport encryption.",
      );
      await url.fill(endpoint);
      const key = panel.getByLabel("API key (optional)", { exact: true });
      await expect(key).toHaveAttribute("type", "password");
      await expect(key).toHaveValue("");
      if (colorScheme === "light") await key.fill("fictional-settings-secret");
      await expect(key).toHaveAccessibleDescription(
        new RegExp(new URL(endpoint).host),
      );
      await panel.getByLabel("Model ID").fill("fixture:model");
      await button("Load models").press("Enter");
      const model = panel.getByRole("combobox", { name: "Model", exact: true });
      await expect(model).toBeVisible();
      await button("Security").press("Enter");
      await button("Stay").press("Enter");
      await expect(model).toBeFocused();
      await expect(panel.getByLabel("Filter models")).toHaveCount(0);
      await model.click();
      const list = panel.getByRole("listbox", { name: "Models" });
      await expect(list.getByRole("option")).toHaveCount(14);
      await model.fill("OTHER-");
      await model.press("ArrowDown");
      await model.press("Enter");
      await expect(model).toHaveValue("Other 1 · other-1");
      await model.click();
      await model.fill("no results");
      await expect(
        panel.getByText("No models match · Selected: other-1"),
      ).toBeInViewport();
      await expect(model).toHaveAccessibleDescription(
        "No models match · Selected: other-1",
      );
      await model.press("Enter");
      await model.press("Escape");
      await expect(model).toBeFocused();
      await expect(model).toHaveValue("Other 1 · other-1");
      await expect(list).toBeHidden();
      await model.click();
      await model.fill("fixture");
      await expect(list.getByRole("option")).toHaveCount(1);
      await expect(list.getByRole("option")).toBeInViewport({ ratio: 1 });
      await expect(model).toBeInViewport({ ratio: 1 });
      await page.screenshot({
        path: "test-results/filter-" + colorScheme + ".png",
      });
      await model.press("Enter");
      await expect(model).toHaveValue("Fixture model · fixture:model");
      await button("Enter model ID manually").click();
      await expect(panel.getByLabel("Model ID")).toHaveValue("fixture:model");
      await button("Choose from list").click();
      expect(lookups).toBe(1);
      await model.scrollIntoViewIfNeeded();
      await page.screenshot({
        path: "test-results/configure-" + colorScheme + ".png",
      });
      expect(
        await panel.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBeTruthy();
      await button("Save integration").press("Enter");
      await expect(button("Manage Judge")).toBeFocused();
      await expect(
        panel.getByText(endpoint + " · fixture:model"),
      ).toBeVisible();
      expect(await (await request.get("/api/project")).text()).not.toContain(
        "fictional-settings-secret",
      );
      expect(
        await page.evaluate(() =>
          JSON.stringify([localStorage, sessionStorage]),
        ),
      ).not.toContain("fictional-settings-secret");
      await page.reload();
      await button("Settings").press("Enter");
      const discover = page.waitForRequest((req) =>
        req.url().endsWith("/api/integrations/models"),
      );
      await button("Manage Judge").press("Enter");
      await expect(url).toHaveValue(endpoint);
      await expect(key).toHaveValue("");
      await expect(panel.getByLabel("Model ID")).toHaveValue("fixture:model");
      if (colorScheme === "light")
        await expect(key).toHaveAccessibleDescription(/saved API key/);
      await page.clock.runFor(700);
      expect(lookups).toBe(1);
      await button("Load models").press("Enter");
      expect((await discover).postDataJSON()).toMatchObject({
        provider: endpoint,
        use_saved_key: colorScheme === "light",
        key: "",
      });
      await expect(model).toHaveValue("Fixture model · fixture:model");
      expect(lookups).toBe(2);
      await button("Remove").press("Enter");
      await button("Confirm removal").press("Enter");
      await expect(button("Configure Judge")).toBeFocused();
      await page.keyboard.press("Escape");
      await expect(button("Settings")).toBeFocused();
    },
  );
}

test("a large model list stays searchable when the keyboard reduces the viewport", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const models = Array.from({ length: 5000 }, (_, i) => ({
    id: "id-" + i,
    name: "Model " + i,
  }));
  await page.route("**/api/integrations/models", (route) =>
    route.fulfill({ json: { status: "available", models } }),
  );
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Settings").click();
  await button("Configure Judge").click();
  await button("Load models").click();
  const model = page.getByRole("combobox", { name: "Model", exact: true });
  await model.click();
  const list = page.getByRole("listbox", { name: "Models" });
  const rows = list.getByRole("option");
  await expect(rows.first()).toHaveAttribute("aria-setsize", "5000");
  const initial = await rows.count();
  expect(initial).toBeLessThan(5000);
  await list.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await expect.poll(() => rows.count()).toBeGreaterThan(initial);
  await page.setViewportSize({ width: 375, height: 320 });
  await expect(model).toBeInViewport({ ratio: 1 });
  await expect(list).toBeInViewport({ ratio: 1 });
  await model.fill("id-4999");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toBeInViewport({ ratio: 1 });
  await rows.first().click();
  await expect(model).toHaveValue("Model 4999 · id-4999");
});

test("a late model list cannot replace a different endpoint's choices", async ({
  page,
}) => {
  const oldEndpoint = "http://first.example.test/v1";
  const endpoint = "http://second.example.test/v1";
  const release = Promise.withResolvers<void>();
  await page.route("**/api/integrations/models", async (route) => {
    const old = route.request().postDataJSON().provider === oldEndpoint;
    if (old) await release.promise;
    const id = old ? "old:model" : "current:model";
    await route.fulfill({
      json: { status: "available", models: [{ id, name: id }] },
    });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Configure Judge" }).click();
  await page.getByRole("combobox", { name: "Provider" }).selectOption("local");
  const oldRequest = page.waitForRequest(
    (req) =>
      req.url().endsWith("/api/integrations/models") &&
      req.postDataJSON().provider === oldEndpoint,
  );
  const url = page.getByLabel("Base URL");
  await url.fill(oldEndpoint);
  const load = page.getByRole("button", { name: "Load models" });
  await load.click();
  const previous = await oldRequest;
  const model = page.getByRole("combobox", { name: "Model", exact: true });
  try {
    await url.fill(endpoint);
    await load.click();
    await model.click();
    await page.getByRole("option", { name: "current:model" }).click();
  } finally {
    release.resolve();
  }
  expect(await previous.response()).toBeNull();
  expect(previous.failure()?.errorText).toMatch(/abort|cancel/i);
  await expect(model).toHaveValue("current:model");
  await model.click();
  await expect(page.getByRole("option", { name: "old:model" })).toHaveCount(0);
});

test("plaintext requires explicit consent in Security", async ({ page }) => {
  let enabled = false;
  await page.route("**/api/integrations/models", (route) =>
    route.fulfill({ json: { status: "unsupported", models: [] } }),
  );
  await page.route(/\/api\/project(\?settings=true)?$/, async (route) => {
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: {
        ...(await response.json()),
        encrypted: false,
        unlock_mode: "plaintext",
        credentials_enabled: enabled,
      },
    });
  });
  await page.route("**/api/settings/plaintext", (route) => {
    enabled = route.request().postDataJSON().enabled;
    return route.fulfill({ json: { enabled } });
  });
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Settings").click();
  await expect(button("Add account")).toHaveCount(0);
  await button("Security").click();
  const consent = page.getByRole("checkbox", {
    name: "Allow plaintext credential storage",
  });
  await expect(consent).not.toBeChecked();
  await expect(page.getByText(/Anyone with these files/)).toBeVisible();
  await consent.press("Space");
  await expect(consent).toBeChecked();
  await button("Integrations").click();
  await expect(button("Add account")).toBeVisible();
  await button("Configure Judge").click();
  await expect(page.getByText("Saved in plaintext.")).toBeVisible();
  await page.route("**/api/integrations", (route) => {
    expect(route.request().headers()["x-studio-storage"]).toBe("plaintext");
    return route.fulfill({ status: 422, json: { detail: "fixture declined" } });
  });
  await page.getByLabel("Model ID").fill("sample");
  await button("Save integration").click();
  await expect(page.getByRole("alert")).toContainText("fixture declined");
});

test("block endpoint aliases and retain a pending save through Escape and navigation", async ({
  page,
}) => {
  let writes = 0;
  await page.route("**/api/integrations/models", (route) => {
    expect(route.request().postDataJSON().provider).not.toBe("openai");
    return route.fulfill({ json: { status: "unsupported", models: [] } });
  });
  await page.goto("/");
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await button("Settings").click();
  await button("Configure Judge").click();
  await page.getByRole("combobox", { name: "Provider" }).selectOption("local");
  const response = Promise.withResolvers<void>();
  await page.route("**/api/integrations", async (route) => {
    writes++;
    await response.promise;
    await route.fulfill({
      status: 422,
      json: { detail: "Provider refused this model" },
    });
  });
  await page.getByLabel("Base URL").fill("openai");
  await page.getByLabel("API key (optional)").fill("fictional-local-key");
  await button("Save integration").click();
  expect(writes).toBe(0);
  await page.getByLabel("Base URL").fill("http://127.0.0.1:8080/v1");
  await expect(page.getByLabel("API key (optional)")).toHaveValue("");
  await page.getByLabel("Model ID").fill("sample");
  const saved = page.waitForResponse("**/api/integrations");
  await button("Save integration").click();
  await expect(button("Saving…")).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(button("Back to workspace")).toBeDisabled();
  await expect(button("Security")).toBeDisabled();
  await expect(button("Configure Chat target")).toBeDisabled();
  response.resolve();
  await saved;
  await expect(page.getByRole("alert")).toContainText(
    "Judge · Provider refused this model",
  );
  await expect(page.getByLabel("Model ID")).toHaveValue("sample");
  await button("Configure Chat target").click();
  await button("Stay").click();
  await expect(page.getByLabel("Model ID")).toHaveValue("sample");
  expect(writes).toBe(1);
});

test("remove local and inactive Wyoming integrations without re-entering the endpoint", async ({
  page,
}) => {
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const integrations: Record<string, object> = {
    judge: {
      role: "judge",
      revision: "abc",
      provider: "http://127.0.0.1:8080/v1",
      model: "example",
    },
    stt: {
      role: "stt",
      revision: "def",
      provider: "wyoming://127.0.0.1:10300",
    },
  };
  await page.route(/\/api\/project(\?settings=true)?$/, async (route) => {
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: {
        ...(await response.json()),
        managed_roles: ["stt"],
        integrations,
      },
    });
  });
  await page.route("**/api/integrations/remove", async (route) => {
    delete integrations[route.request().postDataJSON().role];
    return route.fulfill({ json: { removed: true } });
  });
  await page.goto("/");
  await button("Settings").click();
  for (const role of ["Judge", "Reply transcription"]) {
    const manage = button(
      (role === "Judge" ? "Manage " : "Remove inactive settings for ") + role,
    );
    await manage.click();
    if (role === "Judge") await button("Remove").click();
    else {
      await expect(button("Cancel")).toBeFocused();
      await expect(
        page.getByText(/keep using the server connection/),
      ).toBeVisible();
    }
    await button("Confirm removal").click();
    await expect(manage).toHaveCount(0);
  }
  expect(integrations).toEqual({});
});

test("saving Wyoming and declining setup never approve a download", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 380, height: 700 });
  await page.emulateMedia({ colorScheme: "dark" });
  const project = await (await request.get("/api/project")).json();
  project.managed_roles = [];
  project.integrations = {};
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const port = 10300;
  const provider = "wyoming://127.0.0.1:" + port;
  const calls: unknown[] = [];
  const release = Promise.withResolvers<void>();
  await page.route(/\/api\/project(\?settings=true)?$/, (route) =>
    route.fulfill({ json: project }),
  );
  await page.route("**/api/integrations", (route) => {
    expect(route.request().postDataJSON()).toMatchObject({
      role: "stt",
      provider,
    });
    project.integrations.stt = { role: "stt", provider, revision: "saved" };
    project.integration_revision = "updated";
    project.settings_issues = [
      "Wyoming reply transcription is offline on port 10300. Start your service or set up Faster Whisper under Reply transcription.",
    ];
    project.transcription_setup = [{ port, action: "install" }];
    return route.fulfill({ json: project.integrations.stt });
  });
  await page.route("**/api/integrations/transcription", async (route) => {
    calls.push(route.request().postDataJSON());
    if (calls.length === 1) {
      await release.promise;
      return route.fulfill({
        status: 422,
        json: { detail: "Download failed. Check your connection." },
      });
    }
    project.transcription_setup = [];
    project.settings_issues = [];
    return route.fulfill({ json: project });
  });

  await page.goto("/");
  await button("Settings").click();
  await button("Configure Reply transcription").press("Enter");
  await page
    .getByRole("combobox", { name: "Provider" })
    .selectOption("wyoming");
  await expect(page.getByLabel(/Model name \(optional\)/)).toBeVisible();
  const install = button("Install and start");
  await expect(install).toHaveCount(0);
  await button("Save integration").press("Enter");
  const offer = page.getByRole("group", {
    name: "Use Faster Whisper on port 10300?",
  });
  const summary = offer.getByText("Use Faster Whisper on port 10300?");
  await expect(summary).toBeFocused();
  await expect(offer).toBeInViewport({ ratio: 1 });
  await expect(install).toHaveAccessibleDescription(
    /uv.*PyPI.*Systran.*Hugging Face.*148 MB.*CPU.*WAV/,
  );
  await page.screenshot({ path: "test-results/wyoming-dark.png" });
  await page.keyboard.press("Tab");
  await expect(button("Not now")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(install).toHaveCount(0);
  await expect(page.getByText(provider)).toBeVisible();
  await expect(summary).toBeFocused();
  await summary.press("Enter");
  await expect(install).toBeVisible();
  await button("Back to workspace").click();
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize({ width: 1280, height: 900 });
  await button("Settings").click();
  await expect(install).toBeVisible();
  await offer.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "test-results/wyoming-light.png" });
  expect(calls).toEqual([]);
  await install.press("Enter");
  await expect(
    page.getByRole("status").filter({ hasText: "Installing Faster Whisper" }),
  ).toBeVisible();
  await expect(install).toHaveCount(0);
  release.resolve();
  await expect(page.getByRole("dialog").getByRole("alert")).toHaveText(
    /Download failed/,
  );
  const approval = {
    integration_revision: "updated",
    port,
    action: "install",
    approved: true,
  };
  expect(calls).toEqual([approval]);
  await install.press("Enter");
  await expect(
    page.getByText("Wyoming transcription is ready on port 10300."),
  ).toBeVisible();
  await expect(
    page.getByRole("status", { name: "Configuration warnings" }),
  ).toBeHidden();
  expect(calls).toEqual([approval, approval]);
});

test("a prepared server-managed Wyoming service offers offline startup only", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  project.credentials_enabled = false;
  project.encrypted = false;
  project.managed_roles = ["stt"];
  project.transcription_setup = [{ port: 10419, action: "busy" }];
  await page.route(/\/api\/project(\?settings=true)?$/, (route) =>
    route.fulfill({ json: project }),
  );
  await page.route("**/api/integrations/transcription", (route) => {
    expect(route.request().postDataJSON()).toEqual({
      integration_revision: project.integration_revision,
      port: 10419,
      action: "start",
      approved: true,
    });
    project.transcription_setup = [];
    return route.fulfill({ json: project });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Settings" }).click();
  await expect(
    page.getByText("Setting up Faster Whisper on port 10419…"),
  ).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: /Install and start|Start Faster Whisper/,
    }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Back to workspace" }).click();
  project.transcription_setup = [{ port: 10419, action: "start" }];
  await page.getByRole("button", { name: "Settings" }).click();
  const offer = page.getByRole("group", {
    name: /Faster Whisper on port 10419/,
  });
  await expect(offer).not.toContainText(/PyPI|download|install/i);
  await offer.getByRole("button", { name: "Start Faster Whisper" }).click();
  await expect(
    page.getByText("Wyoming transcription is ready on port 10419."),
  ).toBeVisible();
});
