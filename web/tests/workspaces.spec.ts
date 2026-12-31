import { expect, test, type Page } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { once } from "node:events";
import {
  mkdtempSync,
  readFileSync,
  rmSync,
  appendFileSync,
  writeFileSync,
  existsSync,
  realpathSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const studio = "../.venv/bin/agent-studio";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

function services(page: Page) {
  const base = realpathSync(mkdtempSync(join(tmpdir(), "studio-providers-")));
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

  async function cleanup() {
    for (const server of servers) {
      if (server.exitCode === null && server.signalCode === null) {
        const exited = once(server, "exit");
        server.kill();
        await exited;
      }
    }
    rmSync(base, { recursive: true, force: true });
  }
  return { base, env, create, open, cleanup };
}

test("switch running checkouts and review provider edits with the keyboard", async ({
  page,
}, info) => {
  test.setTimeout(60000);
  const { base, create, open, cleanup } = services(page);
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
    const otherAddress = await open([join(base, "appointments")], second);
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
    const picker = other.getByRole("dialog", { name: "Workspaces" });
    await expect(button(other, "Add workspace")).toBeInViewport();
    await expect(button(other, "Git")).toBeInViewport();
    expect(
      await picker.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    await other.screenshot({ path: info.outputPath("picker-dark.png") });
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
    await cleanup();
  }
});

test("add local and remote workspaces from a non-Git project", async ({
  page,
}, info) => {
  test.setTimeout(60000);
  const { base, env, open, create, cleanup } = services(page);
  try {
    const local = join(base, "legacy");
    execFileSync(
      studio,
      ["init", local, "--legacy", "--plaintext", "--examples"],
      { env },
    );
    const address = await open([local], env);
    const checkout = join(base, "pizza  place");
    execFileSync("git", ["init", "-q", "--template=", checkout]);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto(address);
    const trigger = button(page, "Workspaces");
    await expect(trigger).toContainText("Local workspace");
    await trigger.press("Enter");
    await expect(button(page, "Resources")).toHaveCount(0);
    const add = button(page, "Add workspace");
    await add.press("Enter");
    const form = page.getByRole("dialog", {
      name: "Add workspace",
      exact: true,
    });
    await form.getByLabel("Repository path").fill(checkout);
    await page.screenshot({ path: info.outputPath("add-light.png") });
    await form
      .getByRole("button", { name: "Add workspace", exact: true })
      .press("Enter");
    const config = join(checkout, "studio.config.yml");
    await expect(
      form.getByText("Review the proposed studio.config.yml"),
    ).toBeFocused();
    expect(existsSync(config)).toBe(false);
    await button(page, "Save mapping and add").press("Enter");
    await expect(page.getByText(/Added pizza +place/)).toBeVisible();
    await expect(page.getByText("pizza place", { exact: true })).toHaveCSS(
      "white-space",
      "pre-wrap",
    );
    expect(existsSync(config)).toBe(true);
    const row = page.getByRole("listitem").filter({ hasText: "pizza place" });
    const start = row.getByRole("button", { name: "Open pizza place" });
    await expect(page.getByText(/ags open --id/)).toHaveCount(0);
    await start.press("Enter");
    const setup = page.getByRole("dialog", { name: "Set up encryption" });
    await expect(setup.getByLabel("New passphrase")).toBeFocused();
    await expect(setup.getByLabel("New passphrase")).toHaveAttribute(
      "type",
      "password",
    );
    await page.keyboard.press("Escape");
    await expect(start).toBeFocused();
    await start.press("Enter");
    await expect(setup.getByLabel("New passphrase")).toBeFocused();
    await page.screenshot({ path: info.outputPath("setup-light.png") });
    await setup.getByLabel("New passphrase").fill("short");
    await setup.getByLabel("Confirm passphrase").fill("short");
    await button(page, "Encrypt and open").press("Enter");
    await expect(setup.getByRole("alert")).toContainText("12 characters");
    const password = "test workspace passphrase";
    await setup.getByLabel("New passphrase").fill(password);
    await setup.getByLabel("Confirm passphrase").fill("different input");
    await button(page, "Encrypt and open").press("Enter");
    await expect(setup.getByRole("alert")).toContainText("match");
    await setup.getByLabel("New passphrase").fill(password);
    await setup.getByLabel("Confirm passphrase").fill(password);
    await button(page, "Encrypt and open").press("Enter");
    await expect(page).toHaveTitle(/pizza +place · Agent Studio/);
    const url = new URL(page.url()).origin;
    const project = await (await page.request.get(url + "/api/project")).json();
    expect(project.encrypted).toBe(true);
    expect(project.unlock_mode).toBe("passphrase");
    await trigger.press("Enter");
    await button(page, "Switch to Local workspace").press("Enter");
    await expect(page).toHaveURL(address + "/");
    await trigger.press("Enter");
    await expect(
      page.getByRole("link", { name: "Open pizza place in a new tab" }),
    ).toHaveAttribute("href", url + "/");

    await button(page, "Switch to pizza place").press("Enter");
    await expect(page).toHaveURL(url + "/");
    await trigger.press("Enter");
    await button(page, "Close workspace").press("Enter");
    await button(page, "Close and return").press("Enter");
    await expect(page).toHaveURL(address + "/");
    await trigger.press("Enter");
    await start.press("Enter");
    const unlock = page.getByRole("dialog", { name: "Unlock workspace" });
    await expect(unlock.getByLabel("Passphrase")).toBeFocused();
    await expect(unlock.getByLabel("Passphrase")).toHaveAttribute(
      "type",
      "password",
    );
    await unlock.getByLabel("Passphrase").fill("an incorrect passphrase");
    await button(page, "Unlock and open").press("Enter");
    await expect(unlock.getByRole("alert")).toContainText(
      "Incorrect passphrase",
    );
    await expect(unlock.getByLabel("Passphrase")).toHaveValue("");
    await page.screenshot({ path: info.outputPath("unlock-retry-light.png") });
    await unlock.getByLabel("Passphrase").fill(password);
    await button(page, "Unlock and open").press("Enter");
    await expect(page).toHaveTitle(/pizza +place · Agent Studio/);
    await trigger.press("Enter");
    await button(page, "Switch to Local workspace").press("Enter");
    await expect(page).toHaveURL(address + "/");
    await trigger.press("Enter");

    expect(JSON.stringify(await page.context().storageState())).not.toContain(
      password,
    );
    await page.setViewportSize({ width: 360, height: 750 });
    await page.emulateMedia({ colorScheme: "dark" });
    const settings = join(env.XDG_DATA_HOME, "agent-studio/settings.yaml");
    writeFileSync(settings, "clone_directory: [");
    await add.press("Enter");
    await button(page, "Remote repository").press("Enter");
    const input = form.getByLabel("Repository URL");
    const directory = form.getByLabel("Clone directory");
    const parent = join(base, "clones");
    const issue = form.getByRole("alert");
    await expect(issue).toContainText("Invalid YAML");
    await input.fill("https://git.example.org/team/pizza.git");
    await expect(issue).toContainText("Invalid YAML");
    await expect(button(page, "Clone and add")).toBeDisabled();
    rmSync(settings);
    await button(page, "Retry loading directory").press("Enter");
    await directory.fill(parent);
    await expect(button(page, "Clone and add")).toBeDisabled();
    const dismiss = page.waitForEvent("dialog").then(async (dialog) => {
      const message = dialog.message();
      await dialog.dismiss();
      return message;
    });
    await page.keyboard.press("Escape");
    expect(await dismiss).toContain("Discard the unsaved clone directory");
    await expect(directory).toHaveValue(parent);
    await button(page, "Save directory").press("Enter");
    await expect(
      form.getByText("Clone directory saved for this machine."),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(add).toBeFocused();
    await add.press("Enter");
    await button(page, "Remote repository").press("Enter");
    await expect(directory).toHaveValue(parent);
    const managed = join(base, "controlled  directory");
    writeFileSync(settings, "clone_directory: " + managed + "\n");
    await input.fill("https://git.example.org/team/pizza.git");
    await button(page, "Clone and add").press("Enter");
    await expect(form.getByRole("alert")).toContainText(
      "Clone directory changed",
    );
    await page.keyboard.press("Escape");
    await add.press("Enter");
    await button(page, "Remote repository").press("Enter");
    await expect(directory).toHaveValue(managed);
    await expect(directory).not.toBeEditable();
    await expect(button(page, "Save directory")).toHaveCount(0);
    await input.fill("https://git.example.org/team/pizza.git");
    await expect(form.getByText(/Managed by YAML/)).toBeVisible();
    await expect(
      form.locator("code").filter({ hasText: join(managed, "pizza") }),
    ).toHaveCSS("white-space", "pre-wrap");
    await expect(button(page, "Clone and add")).toBeInViewport();
    await page.screenshot({ path: info.outputPath("add-remote-dark.png") });
    expect(
      await form.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    const clone = join(managed, "pizza");
    await page.route("**/api/workspaces/clone", async (route) => {
      const body = route.request().postDataJSON();
      expect(body.url).toBe("https://git.example.org/team/pizza.git");
      expect(body.revision).toMatch(/^[a-f0-9]{64}$/);
      execFileSync("git", ["init", "-q", "--template=", clone]);
      writeFileSync(
        join(clone, "studio.yaml"),
        "version: 1\nproject: Pizza\nscenarios: []\n",
      );
      await route.fulfill({ json: { path: clone } });
    });
    await button(page, "Clone and add").press("Enter");
    await expect(page.getByText(/Added pizza\./)).toBeVisible();
    await expect(page.getByText("pizza place", { exact: true })).toBeVisible();
    await page.screenshot({ path: info.outputPath("added-dark.png") });
    await button(page, "Open pizza").press("Enter");
    await expect(setup.getByLabel("New passphrase")).toBeFocused();
    await expect(button(page, "Encrypt and open")).toBeInViewport();
    await page.screenshot({ path: info.outputPath("setup-dark.png") });
    await page.keyboard.press("Escape");
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
    const independent = await open(
      [join(base, "independent")],
      create("independent", "vapi"),
    );
    await trigger.press("Enter");
    await button(page, "Switch to independent").press("Enter");
    await expect(page).toHaveURL(independent + "/");
    await expect(page).toHaveTitle("independent · Agent Studio");
    await page.goBack();
    await expect(page).toHaveURL(address + "/");
    await expect(trigger).toContainText("Local workspace");
  } finally {
    await cleanup();
  }
});
