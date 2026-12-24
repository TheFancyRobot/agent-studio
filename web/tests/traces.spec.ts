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
  const save = importDialog.getByRole("button", {
    name: "Import trace",
    exact: true,
  });
  await expect(save).toBeVisible();
  expect((await request.get("/api/trace-files/" + trace.trace)).status()).toBe(
    422,
  );
  await save.press("Enter");
  await expect(importDialog.getByRole("status")).toContainText("Trace saved");
  await preview.press("Enter");
  await expect(importDialog.getByRole("status")).toContainText(
    "Trace already in this workspace",
  );
  expect(await count()).toBe(before + 1);
});
