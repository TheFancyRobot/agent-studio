import { test, expect } from "@playwright/test";
import { recordedTarget } from "../src/Targets";

test("matching Vapi assistant and squad aliases stay distinct in run history", () => {
  for (const mode of ["text", "audio"]) {
    const run = {
      target_account: "vapi.qa",
      target_label: "Booking desk",
      mode,
    };
    const suffix = mode === "audio" ? "-voice.qa" : ".qa";
    const channel = mode === "audio" ? "Voice" : "Chat";
    expect(recordedTarget({ ...run, target: "vapi" + suffix })).toBe(
      "vapi.qa · Booking desk · Assistant · " + channel,
    );
    expect(recordedTarget({ ...run, target: "vapi-squad" + suffix })).toBe(
      "vapi.qa · Booking desk · Squad · " + channel,
    );
  }
});

for (const theme of ["light", "dark"] as const) {
  test(
    "find a change and open exact evidence in " + theme,
    async ({ page, request }) => {
      await page.emulateMedia({ colorScheme: theme });
      if (theme === "dark")
        await page.setViewportSize({ width: 360, height: 800 });
      const change = "voice/#42 & billing? " + theme;
      const launch = async (ref: string, target: string) => {
        const { ids } = await (
          await request.post("/api/runs", {
            data: { selection: "reschedule", change: ref, target },
          })
        ).json();
        await expect
          .poll(
            async () =>
              (await (await request.get("/api/runs/" + ids[0])).json()).busy,
          )
          .toBeFalsy();
        return ids[0];
      };
      await launch(change, "demo-fixed");
      const id = await launch(change, "demo");
      await launch(change + "-other", "demo-fixed");
      await page.goto("/");
      const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
      if (theme === "dark") await button("Toggle navigation").click();
      await button("Changes").press("Enter");
      const dialog = page.getByRole("dialog");
      const input = dialog.getByRole("searchbox");
      await expect(input).toBeFocused();
      await input.fill(change);
      await input.press("Enter");
      const row = dialog.getByRole("button").filter({ hasText: "2/2 judged" });
      await expect(row).toHaveCount(1);
      const group = dialog.getByRole("group", { name: change, exact: true });
      await expect(group).toContainText("1 failed");
      await expect(group).toContainText("1 passed");
      await expect(dialog).toContainText(change + "-other");
      await page.evaluate(() => document.fonts.ready);
      expect(
        await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBe(true);
      await page.screenshot({ path: "test-results/changes-" + theme + ".png" });
      await row.press("Enter");
      await expect(button("All changes")).toBeFocused();
      await expect(
        dialog.getByRole("button").filter({ hasText: /completed/i }),
      ).toHaveCount(2);
      await button("All changes").press("Enter");
      await expect(input).toHaveValue(change);
      await group.getByRole("button", { name: "1 failed" }).press("Enter");
      const filter = dialog.getByRole("combobox", { name: "Run filter" });
      await expect(filter).toHaveValue("fail");
      const items = dialog
        .getByRole("button")
        .filter({ hasText: /completed/i });
      await expect(items).toHaveCount(1);
      await expect(items).toContainText("fail");
      await filter.selectOption("pass");
      await expect(items).toContainText("pass");
      await filter.selectOption("");
      await expect(items).toHaveCount(2);
      await dialog
        .getByRole("button")
        .filter({ hasText: /completed.*fail/i })
        .press("Enter");
      await expect(page).toHaveURL(new RegExp(id + "$"));
      await expect(button("Pin this run")).toBeVisible();
    },
  );
}
