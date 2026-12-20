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
        // Hold a real pre-save poll until the mutation and its reload finish.
        let release!: () => void;
        let fetched!: () => void;
        const suspended = new Promise<void>((r) => (release = r));
        const captured = new Promise<void>((r) => (fetched = r));
        let resume!: () => void;
        const holdNext = new Promise<void>((r) => (resume = r));
        let count = 0;
        await page.route("**" + path, async (route) => {
          count++;
          if (count === 3) await holdNext;
          if (count !== 1) return route.continue();
          const response = await route.fetch();
          fetched();
          await suspended;
          await route.fulfill({ response });
        });
        await captured;
        await input.selectOption("pass");
        await expect(page.getByText("Unsaved", { exact: true })).toBeVisible();
        await save.press("Enter");
        await expect(page.getByText("Reference saved")).toBeVisible();
        await expect(
          page.getByText(/No cited judgment to compare/),
        ).toBeVisible();
        const next = page.waitForRequest("**" + path);
        release();
        // The next poll is only scheduled once the held one has been processed.
        await next;
        try {
          expect(await input.inputValue()).toBe("pass");
          const correction = await request.post(path + "/calibration", {
            data: {
              grade: 1,
              attempt: 1,
              check: "Time",
              previous: "pass",
              expected: "fail",
            },
          });
          expect(correction.ok()).toBe(true);
        } finally {
          resume();
        }
        await expect(input).toHaveValue("fail");
        await page.reload();
        await expect(input).toHaveValue("fail");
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
