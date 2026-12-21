import { test, expect } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const)
  test(
    "record and inspect manual decisions in " + colorScheme,
    async ({ page, request }) => {
      const read = async () => (await request.get("/api/project")).json();
      const project = await read();
      const btn = (name: string) =>
        page.getByRole("button", { name, exact: true });
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      await page.goto("/");
      try {
        if (colorScheme === "dark") await btn("Toggle navigation").click();
        await btn("Confirm an existing booking").click();
        await btn("Edit").click();
        await page.getByLabel("Rule").selectOption("manual");
        await page
          .getByLabel("Grading instructions")
          .fill("Did the agent clearly confirm a time?");
        await btn("Save changes").click();
        await expect(page.getByRole("dialog")).toHaveCount(0);
        await btn("Run test").click();
        await page.getByText("Review manually", { exact: true }).press("Enter");
        await page
          .getByRole("combobox", { name: "Decision", exact: true })
          .selectOption("pass");
        await page
          .getByLabel("Reason", { exact: true })
          .fill("The agent confirmed Thursday at 10.");
        await btn("Save judgment").press("Enter");
        const event = page.getByLabel("Supporting event");
        await expect(event).toBeFocused();
        await event.selectOption("2");
        const review = page
          .locator("details")
          .filter({ has: btn("Save judgment") });
        expect(
          await review.evaluate((e) => e.scrollWidth <= e.clientWidth),
        ).toBe(true);
        await review.screenshot({
          path: "test-results/manual-" + colorScheme + ".png",
        });
        await btn("Save judgment").press("Enter");
        const version = page.getByLabel("Grading version");
        await expect(version).toHaveValue("1");
        await expect(page.getByText("Manual review · web")).toBeVisible();
        await expect(page.getByText("Evidence #2")).toBeVisible();
        await version.selectOption("0");
        await expect(page.getByText("Awaiting manual review.")).toBeVisible();
        await expect(page.getByText("Review manually")).toHaveCount(0);
        await version.selectOption("1");
        await page.getByText("Revise judgment").press("Enter");
        await page
          .getByRole("combobox", { name: "Decision", exact: true })
          .selectOption("inconclusive");
        await page
          .getByLabel("Reason", { exact: true })
          .fill("Cannot confirm the time zone.");
        await btn("Save judgment").press("Enter");
        await expect(version).toHaveValue("2");
        await expect(
          page.getByText("Cannot confirm the time zone."),
        ).toBeVisible();
      } finally {
        expect(
          (
            await request.put("/api/project", {
              data: {
                revision: (await read()).revision,
                source: project.source,
              },
            })
          ).ok(),
        ).toBeTruthy();
      }
    },
  );
