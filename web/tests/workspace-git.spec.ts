import { expect, test as base, type Page } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const test = base.extend<{
  withRemote: boolean;
  checkout: { root: string; git: (...args: string[]) => string };
}>({
  withRemote: [false, { option: true }],
  checkout: async ({ page, withRemote }, use) => {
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
    const args = ["open", root];
    if (withRemote) {
      const remote = join(base, "bare  remote");
      git("init", "--bare", "--template=", "-b", "review/desk", remote);
      git("remote", "add", "origin", remote);
      args.push("--git-remote", "origin");
    }
    const server = spawn(studio, args, { env });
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

test("limit a commit to 100 staged files and allow replacing a selection", async ({
  checkout: { root, git },
  page,
}) => {
  for (let i = 0; i <= 100; ++i) writeFileSync(join(root, "file-" + i), "ok");
  git("add", "--", "file-*");
  for (const name of ["Workspaces", "Git", "Commit files"])
    await button(page, name).press("Enter");
  const files = page.getByRole("checkbox", { name: /^file-/ });
  await expect(files).toHaveCount(101);
  for (let i = 0; i < 100; ++i) await files.nth(i).press("Space");
  const limit = page.getByText(/100-file limit reached/);
  await expect(limit).toBeVisible();
  await expect(files.last()).toBeDisabled();
  await files.first().press("Space");
  await expect(limit).toBeHidden();
  await files.last().press("Space");
  await expect(files.first()).toBeDisabled();
  await expect(files.last()).toBeChecked();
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
    for (const [action, prompt] of [
      ["Stage file", "Replace the staged version?"],
      ["Unstage file", "Unstage this file and discard the staged version?"],
    ]) {
      let message = "";
      page.once("dialog", (d) => {
        message = d.message();
        return d.dismiss();
      });
      await button(page, action).press("Enter");
      expect(message).toContain(prompt);
      expect(git("show", ":" + name)).toBe("In the index");
      expect(git("diff", "--", name)).toContain("+Local edit");
    }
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

test("stage reviewed bytes, commit one file and switch a clean branch", async ({
  checkout: { root, git },
  page,
}, info) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await page.emulateMedia({ colorScheme: "dark" });
  const pathName = "order  desk.md";
  const file = join(root, pathName);
  writeFileSync(file, "Draft\n");
  const original = git("branch", "--show-current");
  const press = (name: string) => button(page, name).press("Enter");
  await press("Workspaces");
  await press("Git");
  await expect(page.getByText("No commits")).toBeVisible();
  const openFile = async (name: string) => {
    await page.getByRole("button").filter({ hasText: name }).press("Enter");
    await expect(button(page, "Stage file")).toBeEnabled();
  };
  await openFile(pathName);
  writeFileSync(file, "Reviewed\n");
  await press("Stage file");
  await expect(page.getByRole("alert")).toContainText("Git changed");
  await page.keyboard.press("Escape");
  for (const path of [pathName, "studio.config.yml", ".gitignore"]) {
    await openFile(path);
    await press("Stage file");
    await expect(
      page.getByText("Staged " + path, { exact: true }),
    ).toBeVisible();
  }
  await press("Commit files");
  const select = async (name: string) =>
    page.getByRole("checkbox", { name }).press("Space");
  await select("studio.config.yml");
  const label = page.getByText(pathName + " · added", { exact: true });
  expect(await label.innerText()).toBe(pathName + " · added");
  await select(pathName);
  await page.getByLabel("Commit message").fill("First version");
  await press("Review commit");
  const review = page.getByRole("dialog", { name: "Review commit" });
  expect(
    await review.getByRole("heading", { name: pathName }).innerText(),
  ).toBe(pathName);
  await expect(review).toContainText("+Reviewed");
  await expect(review).not.toContainText(".gitignore");
  expect(
    await review.evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBeTruthy();
  await page.screenshot({ path: info.outputPath("git-commit-dark.png") });
  writeFileSync(file, "Newer edit\n");
  await press("Create commit");
  await expect(page.getByText(/^Created commit /)).toBeVisible();
  expect(git("show", "HEAD:" + pathName)).toBe("Reviewed");
  expect(git("diff", "--name-only")).toBe(pathName);
  expect(git("diff", "--cached", "--name-only")).toBe(".gitignore");
  await press("Branches");
  await page.getByLabel("New branch name").fill("review/desk");
  await press("Create branch");
  await expect(
    page.getByText("Created and switched to review/desk"),
  ).toBeVisible();
  expect(git("branch", "--show-current")).toBe("review/desk");
  git("add", "-A");
  git("commit", "-qm", "Second version");
  await page.setViewportSize({ width: 1280, height: 760 });
  await page.emulateMedia({ colorScheme: "light" });
  await press("Refresh list");
  await expect(page.getByText("Working tree clean.")).toBeVisible();
  await press("Branches");
  const branches = page.getByRole("dialog", { name: "Branches" });
  const target = branches
    .getByRole("button")
    .filter({ hasText: original + " ·" });
  await expect(target).toBeEnabled();
  await page.screenshot({ path: info.outputPath("git-branches-light.png") });
  page.once("dialog", (d) => d.accept());
  await target.press("Enter");
  await expect(
    page.getByText("Switched to " + original, { exact: true }),
  ).toBeVisible();
  expect(git("branch", "--show-current")).toBe(original);
});

test.describe("remote transfers", () => {
  test.use({ withRemote: true });
  test("publish and pull reviewed commits and stop on divergence", async ({
    checkout: { root, git },
    page,
  }, info) => {
    const press = (name: string) => button(page, name).press("Enter");
    writeFileSync(join(root, "order  notes.md"), "Demo");
    git("add", "-A");
    git("commit", "-qm", "First");
    git("branch", "-M", "review/desk");
    await page.setViewportSize({ width: 320, height: 740 });
    await page.emulateMedia({ colorScheme: "dark" });
    await press("Workspaces");
    await press("Git");
    await press("Remote");
    const dialog = page.getByRole("dialog", { name: "Remote" });
    await expect(dialog).toContainText("origin · review/desk");
    await expect(dialog).toContainText(/bare  remote/, { useInnerText: true });
    await press("Fetch branch");
    await expect(dialog).toContainText("1 ahead · 0 behind");
    await expect(dialog).toContainText("studio.config.yml");
    await expect(
      dialog.getByRole("list", { name: "Changed paths" }),
    ).toContainText(/order  notes\.md/, { useInnerText: true });
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    await page.screenshot({ path: info.outputPath("git-remote-dark.png") });
    await press("Publish branch");
    await expect(page.getByText(/^Pushed through /)).toBeVisible();

    git("config", "branch.review/desk.remote", "origin");
    git("config", "branch.review/desk.merge", "refs/heads/review/desk");
    const other = join(root, "..", "other");
    git("clone", "--no-local", git("remote", "get-url", "origin"), other);
    writeFileSync(join(other, "new file"), "other editor");
    git("-C", other, "add", "-A");
    const push = () => {
      git(
        "-C",
        other,
        "-c",
        "user.name=Other",
        "-c",
        "user.email=other@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qam",
        "External edit",
      );
      git("-C", other, "push", "-q");
    };
    push();
    await page.setViewportSize({ width: 1280, height: 760 });
    await page.emulateMedia({ colorScheme: "light" });
    await press("Refresh list");
    await press("Remote");
    await press("Fetch branch");
    await expect(dialog).toContainText("0 ahead · 1 behind");
    writeFileSync(join(other, "new file"), "second edit");
    push();
    await page.route(
      "**/api/git/fetch",
      async (route) => {
        // Simulate a lost response after Git already updated the tracking ref.
        expect((await route.fetch()).ok()).toBeTruthy();
        await route.fulfill({
          status: 503,
          json: { detail: "Temporary fetch failure" },
        });
      },
      { times: 1 },
    );
    await press("Fetch branch");
    await expect(dialog).toContainText("Temporary fetch failure");
    await expect(button(page, "Pull branch")).toHaveCount(0);
    await press("Fetch branch");
    await expect(dialog).toContainText("0 ahead · 2 behind");
    await page.keyboard.press("Escape");
    await expect(
      page.getByText("origin/review/desk · 0 ahead · 2 behind"),
    ).toBeVisible();
    await press("Remote");
    await press("Fetch branch");
    await expect(dialog).toContainText("0 ahead · 2 behind");
    await page.screenshot({ path: info.outputPath("git-remote-light.png") });
    await press("Pull branch");
    await expect(page.getByText(/^Pulled through /)).toBeVisible();
    expect(git("show", "HEAD:new file")).toBe("second edit");
    writeFileSync(join(other, "new file"), "remote version");
    push();
    writeFileSync(join(root, "new file"), "local version");
    git("commit", "-qam", "Local edit");
    await press("Refresh list");
    await press("Remote");
    await press("Fetch branch");
    await expect(dialog).toContainText("History diverged");
    await expect(button(page, "Pull branch")).toHaveCount(0);
    await expect(button(page, "Push branch")).toHaveCount(0);
    expect(git("show", "HEAD:new file")).toBe("local version");
  });
});
