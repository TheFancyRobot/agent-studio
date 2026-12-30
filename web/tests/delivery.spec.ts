import { expect, test as base, type Page } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const test = base.extend<{ root: string; adapter: string }>({
  adapter: ["vapi", { option: true }],
  root: async ({ page, adapter }, use) => {
    const folder = mkdtempSync(join(tmpdir(), "delivery-review-"));
    const env = Object.fromEntries(
      Object.entries(process.env).filter(
        ([k]) => !k.startsWith("STUDIO_") && !k.startsWith("GIT_"),
      ),
    );
    const server = spawn(
      "../.venv/bin/python",
      ["../tests/delivery_browser.py", folder, adapter],
      { env },
    );
    let log = "";
    server.stdout.on("data", (chunk) => (log += chunk));
    try {
      await expect
        .poll(() => log, { timeout: 10000 })
        .toContain("Open http://127.0.0.1:");
      const address = log.match(/http:\/\/127\.0\.0\.1:\d+/)![0];
      await expect
        .poll(async () =>
          page.request.get(address + "/api/project").then(
            (res) => res.ok(),
            () => false,
          ),
        )
        .toBeTruthy();
      const targets = JSON.parse(
        execFileSync("../.venv/bin/ags", ["workspace", "delivery"], {
          encoding: "utf8",
          env: { ...env, STUDIO_PORT: new URL(address).port },
        }),
      );
      expect(targets.sandbox.account).toBe("org-a");
      expect(targets.sandbox.key_env).toBeUndefined();
      await page.goto(address);
      await use(join(folder, "agents"));
    } finally {
      if (server.exitCode === null && server.signalCode === null) {
        const stopped = once(server, "exit");
        server.kill();
        await stopped;
      }
      rmSync(folder, { recursive: true, force: true });
    }
  },
});

test("review a Vapi dependency plan and reconcile provider IDs with the keyboard", async ({
  root,
  page,
}, info) => {
  const press = (name: string) => button(page, name).press("Enter");
  const dialog = page.getByRole("dialog", { name: "Provider delivery" });
  const target = dialog.getByRole("combobox", {
    name: "Destination",
    exact: true,
  });
  const action = dialog.getByRole("combobox", { name: "Action", exact: true });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ colorScheme: "light" });
  await press("Workspaces");
  await press("Resources");
  await press("Provider delivery");
  await target.selectOption("sandbox");
  await expect(dialog).toContainText("org-a");
  await expect(dialog).toContainText("review");
  await page.screenshot({ path: info.outputPath("delivery-target-light.png") });
  await press("Preview changes");
  await expect(dialog).toContainText("Compare with provider · 3 resources");
  await expect(button(page, "Deploy to provider")).toHaveCount(0);
  await press("Back to delivery");
  await action.selectOption("deploy");
  await press("Preview changes");
  await expect(dialog).toContainText("Depends on tools/ticket");
  await expect(dialog).toContainText("Ask about the receipt.");
  await expect(dialog).not.toContainText("test-credential");
  await expect(button(page, "Deploy to provider")).toBeDisabled();
  await page.setViewportSize({ width: 320, height: 740 });
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(dialog.getByRole("status")).toBeVisible();
  expect(
    await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBeTruthy();
  await page.screenshot({ path: info.outputPath("delivery-diff-dark.png") });
  await dialog.getByRole("checkbox").press("Space");
  await press("Deploy to provider");
  await expect(page.getByText(/^Sent 3 provider changes/)).toBeVisible();
  await press("Provider delivery");
  await target.selectOption("sandbox");
  await expect(action).toHaveValue("reconcile");
  await press("Preview changes");
  await expect(dialog).toContainText("state/desk-dev/state.json");
  await expect(dialog).toContainText("issued-2");
  await dialog.getByRole("checkbox").press("Space");
  await press("Record results");
  await expect(page.getByText(/^Reviewed 3 resources/)).toBeVisible();
  expect(
    JSON.parse(readFileSync(join(root, "state/desk-dev/state.json"), "utf8"))
      .assistants.desk.uuid,
  ).toBe("issued-2");
});

test.describe("ElevenLabs workspace", () => {
  test.use({ adapter: "elevenlabs" });
  test("check a branch version and affected agents before changing a shared tool", async ({
    page,
    root,
  }, info) => {
    const press = (name: string) => button(page, name).press("Enter");
    const dialog = page.getByRole("dialog", { name: "Provider delivery" });
    const select = (name: string, value: string) =>
      dialog.getByRole("combobox", { name, exact: true }).selectOption(value);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.emulateMedia({ colorScheme: "light" });
    await press("Workspaces");
    await press("Resources");
    await press("Provider delivery");
    await select("Destination", "sandbox");
    await expect(dialog).toContainText("Agent branch beta");
    await select("Action", "deploy");
    await expect(button(page, "Preview changes")).toBeDisabled();
    await select("Resource type", "agents");
    await press("Preview changes");
    await expect(dialog).toContainText("Provider version version_A");
    await expect(dialog).toContainText("unpublished agent draft");
    await expect(dialog).toContainText("Agent branch beta · preview");
    await expect(dialog).not.toContainText("tools/ticket");
    await page.screenshot({
      path: info.outputPath("delivery-branch-light.png"),
    });
    await press("Back to delivery");
    await select("Resource type", "tools");
    await page.setViewportSize({ width: 320, height: 740 });
    await page.emulateMedia({ colorScheme: "dark" });
    await press("Preview changes");
    await expect(dialog).toContainText("Affected agents and branches");
    await expect(dialog).toContainText("agent_one / preview (beta)");
    await expect(dialog).toContainText("Shared across agent versions");
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    await page.screenshot({
      path: info.outputPath("delivery-shared-dark.png"),
    });
    await dialog.getByRole("checkbox").press("Space");
    await press("Deploy to provider");
    await expect(page.getByText(/^Sent 1 provider/)).toBeVisible();
    await press("Provider delivery");
    await select("Destination", "sandbox");
    await press("Preview changes");
    await expect(dialog).toContainText("verified · tools/ticket");
    await dialog.getByRole("checkbox").press("Space");
    await press("Record results");
    await expect(page.getByText(/^Reviewed 1/)).toBeVisible();
    expect(readFileSync(join(root, "agents.json"), "utf8")).toContain(
      "preview",
    );
  });
});
