import { expect, test } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync, appendFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("review split definitions by file before saving", async ({ page }) => {
  const base = mkdtempSync(join(tmpdir(), "studio-files-"));
  const root = join(base, "checkout");
  const studio = "../.venv/bin/agent-studio";
  const env = Object.fromEntries(
    Object.entries(process.env).filter(([key]) => !key.startsWith("STUDIO_")),
  );
  env.XDG_DATA_HOME = join(base, "data");
  env.STUDIO_KEY_FILE = join(base, "private.key");
  execFileSync(studio, ["keygen", env.STUDIO_KEY_FILE], { env });
  execFileSync(studio, ["init", root, "--examples"], { env });
  const server = spawn(studio, ["open", root], { env });
  let log = "";
  server.stdout.on("data", (chunk) => (log += chunk));
  try {
    await expect.poll(() => log).toContain("Open http://127.0.0.1:");
    const address = log.match(/http:\/\/127\.0\.0\.1:\d+/)![0];
    await expect
      .poll(async () =>
        page.request.get(address + "/api/project").then(
          (res) => res.ok(),
          () => false,
        ),
      )
      .toBeTruthy();
    const target = join(root, "studio/scenarios/reschedule.yaml");
    const untouched = join(root, "studio/scenarios/confirm.yaml");
    const original = readFileSync(untouched, "utf8");
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    for (const colorScheme of ["light", "dark"] as const) {
      await page.setViewportSize({
        width: colorScheme === "light" ? 1280 : 320,
        height: 760,
      });
      await page.emulateMedia({ colorScheme });
      await page.goto(address);
      await button("Edit").press("Enter");
      await page
        .getByLabel("Name", { exact: true })
        .fill("Reschedule in " + colorScheme);
      await button("Preview").press("Enter");
      const preview = page.getByRole("dialog", { name: "Preview changes" });
      await expect(
        preview.getByText("studio/scenarios/reschedule.yaml", { exact: true }),
      ).toBeVisible();
      await expect(preview).not.toContainText("studio/scenarios/confirm.yaml");
      await preview.getByText("Line changes by file").press("Enter");
      await expect(preview.getByLabel("Proposed changes")).toContainText(
        "+name: Reschedule in " + colorScheme,
      );
      expect(
        await preview.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBeTruthy();
      if (colorScheme === "dark") appendFileSync(target, "# outside edit\n");
      await button("Save changes").press("Enter");
      if (colorScheme === "dark") {
        await expect(preview.getByRole("alert")).toContainText("changed");
        expect(readFileSync(target, "utf8")).toContain("# outside edit");
      } else {
        await expect(preview).toHaveCount(0);
      }
      expect(readFileSync(target, "utf8")).toContain(
        "name: Reschedule in light",
      );
      expect(readFileSync(untouched, "utf8")).toBe(original);
    }
  } finally {
    if (server.exitCode === null && server.signalCode === null) {
      const exited = once(server, "exit");
      server.kill();
      await exited;
    }
    rmSync(base, { recursive: true, force: true });
  }
});
