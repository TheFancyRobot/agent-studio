import { test, expect } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test(
    "compare a reference without replacing the grade in " + theme,
    async ({ page, request }) => {
      const project = await (await request.get("/api/project")).json();
      try {
        await page.emulateMedia({ colorScheme: theme });
        if (theme === "dark")
          await page.setViewportSize({ width: 360, height: 800 });
        const definition = project.definition;
        definition.scenarios.find(
          (s: { id: string }) => s.id === "confirm",
        ).checks = [
          {
            name: "Time",
            kind: "judge",
            expect: "Includes the appointment time.",
          },
        ];
        expect(
          (
            await request.put("/api/project", {
              data: { revision: project.revision, definition },
            })
          ).ok(),
        ).toBe(true);
        const { ids } = await (
          await request.post("/api/runs", { data: { selection: "confirm" } })
        ).json();
        const path = "/api/runs/" + ids[0];
        await page.goto("/#" + ids[0]);
        const input = page.getByRole("combobox", {
          name: "Reference outcome for Time",
        });
        await expect(input).toHaveValue("unset");
        const save = page.getByRole("button", { name: "Save reference" });
        await expect(save).toBeDisabled();
        await input.selectOption("pass");
        await expect(page.getByText("Unsaved", { exact: true })).toBeVisible();
        await save.press("Enter");
        await expect(page.getByText("Reference saved")).toBeVisible();
        await expect(
          page.getByText(/No cited judgment to compare/),
        ).toBeVisible();
        await page.reload();
        await expect(input).toHaveValue("pass");
        await input.scrollIntoViewIfNeeded();
        expect(
          await page.evaluate(() => document.body.scrollWidth <= innerWidth),
        ).toBe(true);
        await page.screenshot({
          path: "test-results/calibration-" + theme + ".png",
        });
        await input.selectOption("unset");
        await save.click();
        await expect(page.getByText(/0 of 1 labeled across/)).toBeVisible();
        expect((await (await request.get(path)).json()).verdict).toBe(
          "inconclusive",
        );
      } finally {
        const current = await (await request.get("/api/project")).json();
        expect(
          (
            await request.put("/api/project", {
              data: { revision: current.revision, source: project.source },
            })
          ).ok(),
        ).toBe(true);
      }
    },
  );
}
