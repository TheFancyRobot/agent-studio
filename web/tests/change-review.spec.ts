import { expect, test } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test(
    "record an optional change outcome without changing the gate in " + theme,
    async ({ page, request, browser, baseURL }) => {
      const change = `review-fixture-${theme}-${test.info().repeatEachIndex}`;
      const launch = await request.post("/api/runs", {
        data: { selection: "reschedule", target: "demo", change },
      });
      await expect(launch).toBeOK();
      const id = (await launch.json()).ids[0];
      const gate = "/api/runs/" + id + "/verification";
      await expect
        .poll(async () => (await (await request.get(gate)).json()).failed)
        .toBe(1);
      const before = await (await request.get(gate)).json();
      await page.emulateMedia({ colorScheme: theme });
      if (theme === "dark")
        await page.setViewportSize({ width: 320, height: 780 });
      await page.goto("/");
      if (theme === "dark")
        await page
          .getByRole("button", { name: "Toggle navigation" })
          .press("Enter");
      await page
        .getByRole("button", { name: "Changes", exact: true })
        .press("Enter");
      const dialog = page.getByRole("dialog", { name: "Changes" });
      const row = dialog.getByRole("group", { name: change, exact: true });
      await row
        .getByRole("button", { name: new RegExp(change) })
        .press("Enter");
      await dialog.getByText("Human review", { exact: true }).press("Enter");
      await dialog.getByLabel("Review outcome").selectOption("pass");
      await dialog.getByLabel("Evidence run IDs (optional)").fill(id);
      await dialog.getByLabel("Reviewer label (optional)").fill("QA fixture");
      await dialog
        .getByLabel("Review note (optional)")
        .fill("Private review note.");
      await expect(
        await request.post("/api/change-review", {
          data: { change, revision: 0, decision: "needs_work" },
        }),
      ).toBeOK();
      await dialog
        .getByRole("button", { name: "Save review outcome" })
        .press("Enter");
      await expect(dialog.getByRole("alert")).toContainText(
        "The review changed",
      );
      await dialog
        .getByRole("button", { name: "Load latest review" })
        .press("Enter");
      await expect(
        dialog.getByText("Latest review loaded. Your draft is still here."),
      ).toBeVisible();
      await expect(dialog.getByLabel("Review note (optional)")).toHaveValue(
        "Private review note.",
      );
      await dialog
        .getByRole("button", { name: "Save review outcome" })
        .press("Enter");
      await expect(
        dialog.getByText("Human review · Pass", { exact: true }),
      ).toBeVisible();
      await dialog
        .getByText("Share review summary", { exact: true })
        .press("Enter");
      await expect(
        dialog.getByLabel("Include review note in copied summary"),
      ).not.toBeChecked();
      await expect(
        dialog.getByLabel(/Include change reference/),
      ).not.toBeChecked();
      await expect(
        dialog.getByLabel("Review summary preview"),
      ).not.toContainText(change);
      await page
        .context()
        .grantPermissions(["clipboard-read", "clipboard-write"]);
      const copy = dialog.getByRole("button", { name: "Copy review summary" });
      await copy.press("Enter");
      const clipboard = () =>
        page.evaluate(() => navigator.clipboard.readText());
      await expect.poll(clipboard).toContain("Human review · Pass");
      expect(await clipboard()).not.toContain("Private review note.");
      expect(await clipboard()).not.toContain(change);
      expect(await clipboard()).not.toContain("QA fixture");
      await dialog.getByLabel("Include review note in copied summary").check();
      await copy.press("Enter");
      await expect.poll(clipboard).toContain("Private review note.");
      expect(await clipboard()).not.toContain(id);
      await dialog.getByLabel(/Include change reference/).check();
      await expect(dialog.getByLabel("Review summary preview")).toContainText(
        id,
      );
      await copy.press("Enter");
      await expect.poll(clipboard).toContain(id);
      expect(await clipboard()).toContain("QA fixture");
      expect(await (await request.get(gate)).json()).toEqual(before);
      expect(
        await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBe(true);
      await dialog.getByLabel("Run filter").selectOption("pass");
      const evidence = dialog.getByRole("button", {
        name: /Open evidence run/,
      });
      await evidence.press("Enter");
      await expect(page).toHaveURL(new RegExp(id + "$"));
      await page
        .getByRole("button", { name: "Back to Changes", exact: true })
        .press("Enter");
      await expect(evidence).toBeFocused();
      await expect(dialog.getByLabel("Run filter")).toHaveValue("pass");
      await expect(dialog.getByText(/no longer on this page/)).toHaveCount(0);
      await dialog
        .getByText("Share review summary", { exact: true })
        .press("Enter");
      await dialog.getByLabel(/Include change reference/).check();
      await dialog
        .getByLabel("Review note (optional)")
        .fill("Draft after opening evidence");
      const peer = await browser.newPage({ baseURL, colorScheme: theme });
      try {
        await peer.goto("/");
        await peer
          .getByRole("button", { name: "Changes", exact: true })
          .press("Enter");
        const review = peer.getByRole("dialog", { name: "Changes" });
        await review
          .getByRole("group", { name: change, exact: true })
          .getByRole("button", { name: new RegExp(change) })
          .press("Enter");
        await review
          .locator("summary")
          .filter({ hasText: "Human review · Pass" })
          .press("Enter");
        await review
          .getByText("Share review summary", { exact: true })
          .press("Enter");
        await expect(
          review.getByLabel("Include review note in copied summary"),
        ).not.toBeChecked();
        await review
          .getByRole("button", { name: /Open evidence run/ })
          .press("Enter");
        await expect(peer).toHaveURL(new RegExp(id + "$"));
        await peer
          .getByRole("button", { name: "Back to Changes", exact: true })
          .press("Enter");
        await review.getByLabel("Review outcome").selectOption("inconclusive");
        await review
          .getByRole("button", { name: "Save review outcome" })
          .press("Enter");
        await expect(
          review.getByText("Review outcome recorded."),
        ).toBeVisible();
        expect(await (await request.get(gate)).json()).toEqual(before);
      } finally {
        await peer.close();
      }
      await dialog
        .getByRole("button", { name: "Refresh results" })
        .press("Enter");
      await expect(
        dialog.getByText("Human review · Inconclusive", { exact: true }),
      ).toBeVisible();
      await expect(
        dialog.getByLabel(/Include change reference/),
      ).not.toBeChecked();
      await expect(dialog.getByLabel("Review note (optional)")).toHaveValue(
        "Draft after opening evidence",
      );
      await dialog
        .getByRole("button", { name: "All changes", exact: true })
        .press("Enter");
      await expect(
        row.getByText("Human review · Inconclusive", { exact: true }),
      ).toBeVisible();
    },
  );
}
