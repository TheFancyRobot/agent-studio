import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";

test("preview and exchange a redacted trace without replay", async ({
  page,
  request,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  const count = async () =>
    (
      await (
        await request.get("/api/runs?change=trace-roundtrip-fixture")
      ).json()
    ).length;
  const before = await count();
  await page.goto("/");
  await page.getByLabel("Change reference").fill("trace-roundtrip-fixture");
  await page
    .getByRole("button", { name: "Run test", exact: true })
    .press("Enter");
  await page
    .getByRole("button", { name: "Preview trace export" })
    .press("Enter");
  const exportDialog = page.getByRole("dialog", { name: "Trace export" });
  await exportDialog
    .getByText("Inspect events", { exact: true })
    .press("Enter");
  await expect(exportDialog.getByText(/parent #/).first()).toBeVisible();
  const downloading = page.waitForEvent("download");
  await exportDialog
    .getByRole("button", { name: "Download redacted trace" })
    .press("Enter");
  const file = await readFile((await (await downloading).path())!);
  const trace = JSON.parse(file.toString());
  expect(Object.keys(trace)).toEqual(["version", "scope", "trace", "events"]);
  await exportDialog.getByRole("button", { name: "Close" }).press("Enter");
  await page.getByRole("button", { name: "Toggle navigation" }).press("Enter");
  await page.getByRole("button", { name: "Import trace file" }).press("Enter");
  const importDialog = page.getByRole("dialog", { name: "Import trace file" });
  await importDialog.getByLabel("Redacted JSON file").setInputFiles({
    name: "trace.json",
    mimeType: "application/json",
    buffer: file,
  });
  const preview = importDialog.getByRole("button", { name: "Preview trace" });
  await preview.press("Enter");
  const result = importDialog.getByRole("status");
  await expect(result).toBeFocused();
  await expect(result).toContainText("Trace preview ready");
  await page.keyboard.press("Tab");
  await expect(importDialog.getByText("Inspect events")).toBeFocused();
  const save = importDialog.getByRole("button", {
    name: "Import trace",
    exact: true,
  });
  await expect(save).toBeVisible();
  expect((await request.get("/api/trace-files/" + trace.trace)).status()).toBe(
    422,
  );
  await save.press("Enter");
  await expect(result).toContainText("Trace saved");
  await expect(result).toBeFocused();
  await preview.press("Enter");
  await expect(result).toContainText("Trace already in this workspace");
  await expect(result).toBeFocused();
  const close = importDialog.getByRole("button", { name: "Close" });
  await page.route("**/api/trace-files/preview", async (route) => {
    await close.focus();
    await route.fulfill({ status: 422, json: { detail: "Review the file." } });
  });
  await preview.press("Enter");
  await expect(importDialog.getByRole("alert")).toHaveText("Review the file.");
  await expect(close).toBeFocused();
  await expect(save).toHaveCount(0);
  await expect(importDialog.getByLabel("Event to cite privately")).toHaveCount(
    0,
  );
  expect(await count()).toBe(before + 1);
});

test("cite an imported event without grading it or sending the trace to a target", async ({
  page,
  request,
}) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize({ width: 320, height: 780 });
  const trace = "c".repeat(32);
  const file = {
    scope: "workspace",
    version: 1,
    trace,
    events: [
      { id: 2, turn: 1, kind: "caller" },
      { id: 7, turn: 1, kind: "tool", parent: 2 },
    ],
  };
  const name = "external-" + crypto.randomUUID();
  const launches: string[] = [];
  page.on("request", (r) => {
    if (
      r.method() === "POST" &&
      /^\/api\/(runs|launch-plans)$/.test(new URL(r.url()).pathname)
    )
      launches.push(r.url());
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Toggle navigation" }).press("Enter");
  await page.getByRole("button", { name: "Import trace file" }).press("Enter");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Redacted JSON file").setInputFiles({
    name: "trace.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(file)),
  });
  const stage = dialog.getByRole("button", { name: "Stage dataset case" });
  await expect(stage).toHaveCount(0);
  await dialog.getByRole("button", { name: "Preview trace" }).press("Enter");
  const save = dialog.getByRole("button", {
    name: "Import trace",
    exact: true,
  });
  await expect(save.or(stage)).toBeVisible();
  if (await save.isVisible()) await save.press("Enter");
  await stage.press("Enter");
  const event = dialog.getByLabel("Event to cite privately");
  await expect(event).toBeFocused();
  await event.pressSequentially("#7");
  await expect(event).toHaveValue("7");
  await event.press("Tab");
  await expect(stage).toBeFocused();
  await stage.press("Enter");
  await expect(dialog).toContainText("#7 · turn 1 · tool · parent #2");
  await expect(dialog.getByText("Failed checks to cite privately")).toHaveCount(
    0,
  );
  await expect(dialog.getByLabel("Fictional caller input")).toHaveValue("");
  await dialog.getByLabel("Fictional caller input").fill("Fictional change");
  await dialog.getByLabel("Fictional expected value").fill("Friday");
  await dialog.getByLabel("Destination dataset").fill(name);
  await dialog
    .getByRole("button", { name: "Preview curated cases" })
    .press("Enter");
  const preview = dialog.getByRole("region", { name: "Curation preview" });
  await expect(preview).toContainText("1 added · 0 unchanged");
  await expect(preview).not.toContainText(trace);
  await expect(preview.getByRole("status")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(preview.getByRole("button")).toBeFocused();
  await preview
    .getByRole("button", { name: "Save curated revision" })
    .press("Enter");
  await expect(dialog.getByRole("status")).toHaveText(
    `Saved 1 case to ${name}.`,
  );
  await expect(dialog.getByRole("status")).toBeFocused();
  const dataset = await (await request.get("/api/datasets/" + name)).json();
  expect(JSON.stringify(dataset)).not.toContain(trace);
  expect(dataset.cases[0].tags).toEqual([]);
  await dialog
    .getByRole("button", { name: "Datasets", exact: true })
    .press("Enter");
  await dialog.getByLabel("Saved dataset").selectOption(name);
  await dialog.getByText("Private source evidence").press("Enter");
  await expect(dialog.getByText("Imported trace")).toContainText(trace);
  await expect(dialog.getByText("Imported trace")).toContainText(
    "#7 · turn 1 · tool",
  );
  await expect(dialog).toHaveJSProperty(
    "scrollWidth",
    await dialog.evaluate((el) => el.clientWidth),
  );
  expect(launches).toEqual([]);
});
