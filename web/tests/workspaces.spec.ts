import { expect, test, type Page } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync, appendFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const studio = "../.venv/bin/agent-studio";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

test("switch running checkouts and review provider edits with the keyboard", async ({
  page,
}, info) => {
  test.setTimeout(60000);
  const base = mkdtempSync(join(tmpdir(), "studio-providers-"));
  const servers: ChildProcess[] = [];
  const env = Object.fromEntries(
    Object.entries(process.env).filter(([key]) => !key.startsWith("STUDIO_")),
  );
  env.XDG_DATA_HOME = join(base, "private");
  function create(name: string, provider: string) {
    const local = { ...env, STUDIO_KEY_FILE: join(base, name + ".key") };
    execFileSync(studio, ["keygen", local.STUDIO_KEY_FILE], { env: local });
    execFileSync(studio, ["init", join(base, name), "--provider", provider], {
      env: local,
    });
    return local;
  }

  async function open(args: string[], local: NodeJS.ProcessEnv) {
    const server = spawn(studio, ["open", ...args], { env: local });
    servers.push(server);
    let log = "";
    server.stdout.on("data", (chunk) => (log += chunk));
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
    return address;
  }

  try {
    const first = create("repair-desk", "vapi");
    const second = create("appointments", "elevenlabs");
    const address = await open([join(base, "repair-desk")], first);
    await page.setViewportSize({ width: 1280, height: 760 });
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto(address);
    await expect(page).toHaveTitle("repair-desk · Agent Studio");
    const trigger = button(page, "Workspaces");
    await trigger.press("Enter");
    const search = page.getByRole("searchbox", { name: "Find checkouts" });
    await search.fill("appointments");
    await expect(page.getByText("Current", { exact: true })).toHaveCount(0);
    await expect(page.getByText("Stopped")).toBeVisible();
    const command = (
      await page.locator("pre").filter({ hasText: "ags open --id" }).innerText()
    ).split(" ");
    const otherAddress = await open(command.slice(2), second);
    await button(page, "Refresh list").press("Enter");
    const link = page.getByRole("link", {
      name: "Open appointments in a new tab",
    });
    await expect(link).toHaveAttribute("href", otherAddress + "/");
    await search.clear();
    await page.screenshot({ path: info.outputPath("picker-light.png") });
    const opened = page.context().waitForEvent("page");
    await link.press("Enter");
    const other = await opened;
    await expect(other).toHaveTitle("appointments · Agent Studio");
    await other.setViewportSize({ width: 320, height: 740 });
    await other.emulateMedia({ colorScheme: "dark" });
    await button(other, "Workspaces").press("Enter");
    await button(other, "Resources").press("Enter");
    await button(other, "New resource").press("Enter");
    await other.getByLabel("Resource ID", { exact: true }).fill("desk");
    await other
      .getByLabel("File contents")
      .fill('{"name": "Appointment desk"}');
    const pending = Promise.withResolvers<void>();
    await other.route("**/api/resources/preview", async (route) => {
      await pending.promise;
      await route.continue();
    });
    await button(other, "Preview changes").press("Enter");
    try {
      for (const name of [
        "Provider, environment and resource",
        "Resource ID",
        "Format",
        "File contents",
      ])
        await expect(other.getByLabel(name)).toBeDisabled();
    } finally {
      pending.resolve();
    }
    const diff = other.getByLabel("Proposed changes");
    await expect(diff).toContainText("+++ agents.json");
    await expect(diff).toContainText("+++ agent_configs/desk.json");
    await expect(other.locator("html")).toHaveAttribute("data-theme", "night");
    const review = other.getByRole("dialog", {
      name: "Review resource changes",
    });
    expect(
      await review.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    await other.screenshot({
      path: info.outputPath("provider-preview-dark.png"),
    });
    await button(other, "Save changes").press("Enter");
    await expect(
      other
        .getByRole("dialog", { name: "Workspaces", exact: true })
        .getByRole("status")
        .filter({ hasText: /^Saved / }),
    ).toContainText("Saved agent_configs/desk.json");
    expect(
      JSON.parse(readFileSync(join(base, "appointments/agents.json"), "utf8"))
        .agents,
    ).toEqual([{ config: "agent_configs/desk.json" }]);
    await other.keyboard.press("Escape");
    await expect(button(other, "Workspaces")).toBeFocused();
    expect(
      await other.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
    await other.close();

    await button(page, "Resources").press("Enter");
    await expect(page.getByText("agent_configs/desk.json")).toHaveCount(0);
    await button(page, "New resource").press("Enter");
    await page.getByLabel("Resource ID", { exact: true }).fill("desk");
    const source =
      "---\nname: Repair desk\nmodel:\n  toolIds: [hours]\n---\nWelcome.\n";
    await page.getByLabel("File contents").fill(source);
    await button(page, "Preview changes").press("Enter");
    await expect(page.getByText(/Missing in this environment/)).toContainText(
      "tools/hours",
    );
    await button(page, "Save changes").press("Enter");
    const relative = "resources/dev/assistants/desk.md";
    const path = join(base, "repair-desk", relative);
    await expect(
      page
        .getByRole("dialog", { name: "Workspaces", exact: true })
        .getByRole("status")
        .filter({ hasText: /^Saved / }),
    ).toContainText("Saved " + relative);
    expect(readFileSync(path, "utf8")).toBe(source);
    await page.getByRole("searchbox", { name: "Find resources" }).fill("desk");
    await page.getByRole("button").filter({ hasText: relative }).press("Enter");
    const editor = page.getByLabel("File contents");
    await expect(editor).toHaveValue(source);
    await editor.fill(source + "Please wait.");
    await page.screenshot({ path: info.outputPath("provider-edit-light.png") });
    await button(page, "Preview changes").press("Enter");
    await expect(page.getByLabel("Proposed changes")).toContainText(
      "+Please wait.",
    );
    appendFileSync(path, "Outside edit");
    await button(page, "Save changes").press("Enter");
    await expect(page.getByRole("alert")).toContainText("changed");
    await button(page, "Back to editor").press("Enter");
    await expect(editor).toHaveValue(source + "Please wait.");
    expect(readFileSync(path, "utf8")).toBe(source + "Outside edit");
    page.once("dialog", (prompt) => prompt.accept());
    await page.keyboard.press("Escape");
    await expect(editor).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
  } finally {
    for (const server of servers) {
      if (server.exitCode === null && server.signalCode === null) {
        const exited = once(server, "exit");
        server.kill();
        await exited;
      }
    }
    rmSync(base, { recursive: true, force: true });
  }
});
