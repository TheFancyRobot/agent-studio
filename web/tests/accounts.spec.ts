import { expect, test } from "@playwright/test";
import type { Project } from "../src/types";

for (const theme of ["Dark", "Light"]) {
  test(
    "connect and choose discovered provider targets in " + theme,
    async ({ page }) => {
      if (theme === "Dark")
        await page.setViewportSize({ width: 390, height: 844 });
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const account = page.getByRole("region", { name: "Provider accounts" });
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
      const catalog: Project["targets"] = {
        [assistant]: {
          ...registered,
          kind: "assistant",
          label: "Scheduling desk",
        },
        [squad]: { ...registered, kind: "squad", label: "Support team" },
      };
      let saved: Project["accounts"][number] | undefined;
      await page.route("**/api/project", async (route) => {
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
        saved = {
          ...ref,
          revision: String(Number(ref.revision) + 1),
          checked: "2026-01-01T00:00:00Z",
          targets: Object.keys(catalog),
          catalog_loaded: true,
          catalog_count: Object.keys(catalog).length,
          voice: false,
          overridden: false,
        };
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
          response.url().endsWith("/api/project") &&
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
        label: "Scheduling desk · Assistant · Chat",
      });
      await expect(target).toHaveValue(assistant);
      await target.selectOption({ label: "Support team · Squad · Chat" });
      await expect(target).toHaveValue(squad);
      await button("Refresh targets").click();
      await expect(
        page.getByRole("status").filter({ hasText: "Target list updated." }),
      ).toBeVisible();
      await expect(
        target.getByRole("option", {
          name: "New assistant · Assistant · Chat",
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
      await button("Remove").click();
      await expect(button("Cancel")).toBeFocused();
      await button("Cancel").press("Enter");
      await button("Remove").click();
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
