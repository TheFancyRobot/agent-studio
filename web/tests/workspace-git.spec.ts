import { expect, test as base, type Page } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const test = base.extend<{
  checkout: { root: string; git: (...args: string[]) => string };
}>({
  checkout: async ({ page }, use) => {
    const base = mkdtempSync(join(tmpdir(), "studio-git-"));
    const root = join(base, "workspace");
    const studio = "../.venv/bin/ags";
    const env = Object.fromEntries(
      Object.entries(process.env).filter(
        ([k]) => !k.startsWith("STUDIO_") && !k.startsWith("GIT_"),
      ),
    );
    env.XDG_DATA_HOME = join(base, "data");
    env.STUDIO_KEY_FILE = join(base, "private.key");
    const git = (...args: string[]) =>
      execFileSync("git", ["-C", root, ...args], {
        env,
        encoding: "utf8",
      }).trim();
    execFileSync(studio, ["keygen", env.STUDIO_KEY_FILE], { env });
    execFileSync(studio, ["init", root, "--provider", "vapi"], { env });
    git("config", "user.name", "Studio tests");
    git("config", "user.email", "studio@example.invalid");
    git("config", "commit.gpgsign", "false");
    const server = spawn(studio, ["open", root], { env });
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
      await page.goto(address);
      await use({ root, git });
    } finally {
      if (server.exitCode === null && server.signalCode === null) {
        const exit = once(server, "exit");
        server.kill();
        await exit;
      }
      rmSync(base, { recursive: true, force: true });
    }
  },
});

test("review staged and working copy changes separately with the keyboard", async ({
  checkout: { root, git },
  page,
}, info) => {
  const name = "help  desk.md";
  const file = join(root, name);
  writeFileSync(file, "Original\n");
  git("add", "-A");
  git("commit", "-qm", "Start");
  writeFileSync(file, "In the index\n");
  git("add", "--", name);
  writeFileSync(file, "Local edit\n");
  writeFileSync(join(root, "private.key"), "Hidden");
  const before = git("status", "--short");
  for (const colorScheme of ["light", "dark"] as const) {
    await page.setViewportSize({
      width: colorScheme === "light" ? 1280 : 320,
      height: 740,
    });
    await page.emulateMedia({ colorScheme });
    await button(page, "Workspaces").press("Enter");
    await button(page, "Git").press("Enter");
    const dialog = page.getByRole("dialog", {
      name: "Workspaces",
      exact: true,
    });
    await expect(dialog).toContainText(git("branch", "--show-current"));
    await expect(dialog).toContainText("1 excluded change");
    await expect(dialog).not.toContainText("private.key");
    await page
      .getByRole("searchbox", { name: "Find changed files" })
      .fill("desk");
    const row = dialog.getByRole("button", { name: /help desk.md/ });
    await expect(row.getByText(name)).toHaveCSS("white-space", "pre-wrap");
    await expect(row).toContainText("Staged · modified / Unstaged · modified");
    await row.press("Enter");
    const staged = page.getByRole("region", { name: "Staged", exact: true });
    const working = page.getByRole("region", { name: "Unstaged", exact: true });
    await expect(staged).toContainText("+In the index");
    await expect(staged).not.toContainText("Local edit");
    await expect(working).toContainText("+Local edit");
    const diff = page.getByRole("dialog", { name: "help desk.md" });
    await expect(diff.getByRole("heading", { name })).toHaveCSS(
      "white-space",
      "pre-wrap",
    );
    for (const el of [dialog, diff])
      expect(
        await el.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBeTruthy();
    await page.screenshot({
      path: info.outputPath("git-review-" + colorScheme + ".png"),
    });
    await page.keyboard.press("Escape");
    await expect(row).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(button(page, "Workspaces")).toBeFocused();
  }
  expect(git("status", "--short")).toBe(before);
});
