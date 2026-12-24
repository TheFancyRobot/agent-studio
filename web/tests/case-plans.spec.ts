import { expect, test } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const) {
  test(
    "preview case imports and recover a mock launch plan in " + colorScheme,
    async ({ page, request }) => {
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 320, height: 780 });
      await page.goto("/");
      if (colorScheme === "dark")
        await page
          .getByRole("button", { name: "Toggle navigation" })
          .press("Enter");
      await page
        .getByRole("button", { name: "Datasets and test plans" })
        .press("Enter");
      const dialog = page.getByRole("dialog", {
        name: "Datasets and test plans",
      });
      const name = "booking-" + colorScheme;
      await dialog.getByLabel("Dataset name").fill(name);
      await dialog
        .getByLabel("Case source")
        .fill("id,input.day\ncase-a,Friday\ncase-a,Thursday");
      await dialog
        .getByRole("button", { name: "Preview import" })
        .press("Enter");
      await expect(dialog.getByRole("alert")).toContainText(
        "Row 3 · Duplicate case ID",
      );
      await expect(
        dialog.getByRole("button", { name: "Save revision" }),
      ).toHaveCount(0);
      await dialog
        .getByLabel("Case source")
        .fill("id,input.day,tags\ncase-a,Friday,booking");
      await dialog
        .getByRole("button", { name: "Preview import" })
        .press("Enter");
      await expect(dialog.getByRole("status")).toContainText(
        "1 case · 1 added",
      );
      const before = (await (await request.get("/api/runs")).json()).length;
      await expect(await request.get("/api/datasets/" + name)).not.toBeOK();
      await dialog
        .getByRole("button", { name: "Save revision" })
        .press("Enter");
      await expect(dialog.getByRole("status")).toContainText(
        "Saved dataset revision",
      );
      const project = await (await request.get("/api/project")).json();
      const template = { ...project.definition.scenarios[0], id: name };
      project.definition.scenarios.push(template);
      template.turns = [
        "I need to move my appointment.",
        "{{input.day}} morning, please.",
      ];
      const updated = await request.put("/api/project", {
        data: { revision: project.revision, definition: project.definition },
      });
      expect(updated.ok()).toBe(true);
      await dialog
        .getByRole("button", { name: "Launch plan", exact: true })
        .press("Enter");
      await dialog.getByLabel("Use saved cases (optional)").selectOption(name);
      await dialog.getByLabel("Scenario template").selectOption(template.id);
      await dialog
        .getByRole("button", { name: "Preview launch plan" })
        .press("Enter");
      const review = dialog.getByRole("region", {
        name: "Launch plan preview",
      });
      await expect(review).toContainText(
        "2 planned attempts · local mock text",
      );
      await review.getByText("Inspect resolved cases").press("Enter");
      await expect(
        review.getByText("Friday morning, please.", { exact: true }),
      ).toBeVisible();
      expect((await (await request.get("/api/runs")).json()).length).toBe(
        before,
      );
      const path = "**/api/launch-plans";
      await page.route(
        path,
        async (route) => {
          const accepted = await route.fetch();
          expect(accepted.status()).toBe(202);
          await route.abort();
        },
        { times: 1 },
      );
      await review
        .getByRole("button", { name: "Start 2 attempts" })
        .press("Enter");
      await expect(dialog.getByRole("alert")).toBeVisible();
      const retry = review.getByRole("button", { name: "Retry same request" });
      await expect(retry).toBeEnabled();
      await retry.press("Enter");
      const receipt = dialog.getByRole("region", { name: "Launch receipt" });
      await expect(receipt.getByRole("status")).toContainText(
        "2 of 2 runs finished",
      );
      expect((await (await request.get("/api/runs")).json()).length).toBe(
        before + 2,
      );
      await expect(dialog).toHaveJSProperty(
        "scrollWidth",
        await dialog.evaluate((element) => element.clientWidth),
      );
      await receipt
        .getByRole("button", { name: /Open run/ })
        .last()
        .press("Enter");
      await expect(dialog).toHaveCount(0);
      await expect(
        page.getByText(/Dataset .*revision .*case case-a/),
      ).toBeVisible();
    },
  );
}
