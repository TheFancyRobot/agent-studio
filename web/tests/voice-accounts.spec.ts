import { expect, test } from "@playwright/test";
import type { Project } from "../src/types";

for (const theme of ["Dark", "Light"]) {
  test(
    "save and switch voice providers with the keyboard in " + theme,
    async ({ page }) => {
      if (theme === "Dark")
        await page.setViewportSize({ width: 320, height: 700 });
      const project: Project = await (
        await page.request.get("/api/project")
      ).json();
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const account = page.getByRole("region", { name: "Provider accounts" });
      const fitsDialog = () =>
        page
          .getByRole("dialog")
          .evaluate((e) => e.scrollWidth <= e.clientWidth);
      const provider = account.getByRole("combobox", {
        name: "Provider",
        exact: true,
      });
      const key = account.getByLabel("Private API key");
      const instructions = account.getByLabel("Session instructions");
      let lookups = 0;
      let saves = 0;
      let calls = 0;
      await page.route(/\/api\/project(\?settings=true)?$/, (r) =>
        r.fulfill({ json: project }),
      );
      await page.route("**/api/runs", (r) => {
        if (r.request().method() === "POST") {
          calls++;
          return r.abort();
        }
        return r.continue();
      });
      await page.route("**/api/accounts/realtime-models", (route) => {
        lookups++;
        const data = route.request().postDataJSON();
        expect(data).toEqual(
          lookups === 1
            ? { key: "sample-openai" }
            : {
                account: {
                  name: "qa",
                  provider: "openai-realtime",
                  revision: "2",
                },
              },
        );
        return route.fulfill({
          json: {
            status: "available",
            models: [
              { id: "gpt-realtime", name: "gpt-realtime" },
              { id: "gpt-realtime-mini", name: "gpt-realtime-mini" },
            ],
          },
        });
      });
      await page.route("**/api/accounts", (route) => {
        const body = route.request().postDataJSON();
        saves++;
        const realtime = saves === 2;
        const id = realtime ? "openai-realtime" : "elevenlabs";
        const savedProvider = id + ".qa";
        const target = savedProvider + "." + "a".repeat(24);
        const fields = realtime
          ? { model: "gpt-realtime-mini", output_voice: "cedar" }
          : {};
        expect(body).toEqual({
          provider: id,
          name: "qa",
          revision: "",
          voice: true,
          key: realtime ? "sample-openai" : "sample-eleven",
          ...fields,
          ...(realtime ? { instructions: "Fictional prompt." } : {}),
        });
        project.targets[target] = {
          mode: "audio",
          version: "fixture",
          tools: "external",
          mock_tools: [],
          speech: {},
          account: savedProvider,
          kind: realtime ? "model" : "agent",
          label: realtime ? "gpt-realtime-mini · cedar" : "Booking",
        };
        const saved = {
          provider: id,
          name: "qa",
          targets: [target],
          voice: true,
          revision: String(saves),
          catalog_loaded: true,
          catalog_count: 1,
          checked: "2026-12-30T00:00:00Z",
          overridden: false,
          ...fields,
        };
        project.accounts.push(saved);
        return route.fulfill({ json: saved });
      });
      await page.goto("/");
      await button("Settings").click();
      await button("Preferences").click();
      await button(theme).click();
      await button("Integrations").click();
      await button("Add account").press("Enter");
      await provider.selectOption({ label: "OpenAI Realtime" });
      await page.getByLabel("Profile name").fill("qa");
      await key.fill("old-key");
      await instructions.fill("old prompt");
      await provider.selectOption({ label: "ElevenLabs Agents" });
      await expect(key).toHaveValue("");
      await expect(instructions).toHaveCount(0);
      await expect(account.getByRole("checkbox")).toHaveCount(0);
      await expect(account).toContainText("trigger agent tools");
      await expect(account).toContainText("agent_response_complete");
      expect(await fitsDialog()).toBe(true);
      await key.fill("sample-eleven");
      await button("Verify and save").press("Enter");
      await expect(account.getByText("1 target discovered")).toBeVisible();
      await button("Add account").press("Enter");
      await provider.selectOption({ label: "OpenAI Realtime" });
      await page.getByLabel("Profile name").fill("qa");
      await expect(button("Load models")).toBeDisabled();
      await key.fill("sample-openai");
      await expect(instructions).toHaveValue("");
      await expect(key).toHaveAttribute("type", "password");
      expect(lookups).toBe(0);
      await button("Load models").press("Enter");
      const models = account.getByRole("combobox", {
        name: "Model",
        exact: true,
      });
      await models.fill("mini");
      await models.press("Enter");
      await account.getByLabel("Model voice").selectOption("cedar");
      await instructions.fill("Fictional prompt.");
      expect(await fitsDialog()).toBe(true);
      await page.screenshot({
        path: "test-results/realtime-" + theme + ".png",
      });
      await button("Verify and save").press("Enter");
      await expect(
        account.getByText("gpt-realtime-mini · cedar"),
      ).toBeVisible();
      await button("Manage openai-realtime.qa").press("Enter");
      await expect(key).toHaveValue("");
      await expect(instructions).toHaveValue("");
      await expect(account.getByLabel("Model ID")).toHaveValue(
        "gpt-realtime-mini",
      );
      await expect(account.getByLabel("Model voice")).toHaveValue("cedar");
      await button("Load models").press("Enter");
      await expect(models).toBeVisible();
      await models.fill("gpt-realtime");
      await models.press("Enter");
      await expect(models).toHaveValue("gpt-realtime");
      await button("Back to workspace").click();
      await expect(
        page.getByRole("dialog", { name: "Discard unsaved changes?" }),
      ).toBeVisible();
      await button("Stay").click();
      await expect(models).toBeFocused();
      await models.press("Escape");
      await expect(models).toHaveValue("gpt-realtime");
      await account
        .getByRole("button", { name: "Cancel", exact: true })
        .press("Enter");
      await button("Back to workspace").click();
      const target = page.getByRole("combobox", {
        name: "Target",
        exact: true,
      });
      await target.selectOption({
        label: "elevenlabs.qa · Booking · Agent · Voice",
      });
      await expect(target).toHaveValue(/^elevenlabs\.qa\./);
      await target.selectOption({
        label: "openai-realtime.qa · gpt-realtime-mini · cedar · Model · Voice",
      });
      await expect(target).toHaveValue(/^openai-realtime\.qa\./);
      expect(lookups).toBe(2);
      expect(saves).toBe(2);
      expect(calls).toBe(0);
      expect(
        await page.evaluate(() =>
          JSON.stringify([localStorage, sessionStorage]),
        ),
      ).not.toMatch(/sample-openai|sample-eleven|Fictional prompt/);
    },
  );
}
