import { test, expect } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const)
  test(
    "inspect an evaluator check without a configured plugin in " + colorScheme,
    async ({ page, request }) => {
      const read = async () => (await request.get("/api/project")).json();
      const original = await read();
      const btn = (name: string) =>
        page.getByRole("button", { name, exact: true });
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 760 });
      await page.goto("/");
      try {
        if (colorScheme === "dark") await btn("Toggle navigation").click();
        await btn("Confirm an existing booking").click();
        await btn("Edit").click();
        await page.getByLabel("Rule").selectOption("evaluator");
        const warning = page.getByText(
          "No evaluator configured. This check will be inconclusive.",
        );
        await expect(warning).toBeVisible();
        await page.getByLabel("Expected value").fill("1");
        const rule = page.getByLabel("Rule");
        await rule.evaluate((element) =>
          element.scrollIntoView({ block: "center" }),
        );
        expect(
          await rule.evaluate((element) => element.clientWidth),
        ).toBeGreaterThan(196);
        await page.getByRole("dialog").screenshot({
          path: "test-results/evaluator-" + colorScheme + ".png",
        });
        await btn("Save changes").press("Enter");
        await expect(page.getByRole("dialog")).toBeHidden();
        await btn("Run test").click();
        await expect(
          page.getByText("No evaluator configured.", { exact: true }),
        ).toBeVisible();
        await expect(page.getByText("Evaluator · Unavailable")).toBeVisible();
      } finally {
        expect(
          (
            await request.put("/api/project", {
              data: {
                revision: (await read()).revision,
                source: original.source,
              },
            })
          ).ok(),
        ).toBeTruthy();
      }
    },
  );
