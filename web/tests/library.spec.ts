import { test, expect } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const)
  test(
    "share and detach caller fixtures and rubrics in " + colorScheme,
    async ({ page, request }) => {
      const read = async () => (await request.get("/api/project")).json();
      const original = await read();
      const btn = (name: string) =>
        page.getByRole("button", { name, exact: true });
      const dialog = page.getByRole("dialog");
      const fixture = page.getByRole("combobox", {
        name: "Caller fixture",
        exact: true,
      });
      const rubric = page.getByRole("combobox", {
        name: "Evaluation rubric",
        exact: true,
      });
      const turn = page.getByLabel("Turn 1", { exact: true });
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      await page.goto("/");
      try {
        if (colorScheme === "dark") await btn("Toggle navigation").click();
        await btn("Confirm an existing booking").click();
        await btn("Edit").click();
        await fixture.selectOption("+");
        await page.getByLabel("New fixture ID").fill("status");
        await rubric.selectOption("+");
        await page.getByLabel("New rubric ID").fill("date");
        await btn("Preview").press("Enter");
        await expect(dialog).toContainText("turns: status");
        await expect(dialog).toContainText("checks: date");
        expect((await read()).source).toEqual(original.source);
        await btn("Save changes").click();
        await expect(dialog).toBeHidden();
        if (colorScheme === "dark") await btn("Toggle navigation").click();
        await btn("New scenario").click();
        await page.getByLabel("Name", { exact: true }).fill("Second booking");
        await page.getByLabel("Scenario ID").fill("second");
        await turn.fill("Local draft");
        await fixture.selectOption("+");
        await page.getByLabel("New fixture ID").fill("status");
        await btn("Preview").click();
        await expect(page.getByRole("alert")).toContainText("new fixture ID");
        await fixture.selectOption("status");
        await expect(page.getByRole("alert")).toHaveCount(0);
        await rubric.selectOption("date");
        await expect(dialog).toContainText("When is my next appointment?");
        await expect(dialog).toContainText("Give the date and time");
        await fixture.selectOption("");
        await expect(turn).toHaveValue("Local draft");
        await fixture.selectOption("status");
        await fixture.focus();
        expect(
          await dialog.evaluate((e) => e.scrollWidth <= e.clientWidth),
        ).toBe(true);
        await dialog.screenshot({
          path: "test-results/library-" + colorScheme + ".png",
        });
        await btn("Save changes").press("Enter");
        await expect(dialog).toBeHidden();
        expect((await read()).definition.scenarios.at(-1)).toMatchObject({
          turns: "status",
          checks: "date",
        });
        await btn("Edit").click();
        await expect(rubric).toHaveValue("date");
        await fixture.selectOption("");
        await expect(turn).toHaveValue("When is my next appointment?");
        await turn.fill("When is my appointment?");
        await btn("Save changes").click();
        await expect(dialog).toBeHidden();
        const saved = (await read()).definition;
        expect(saved.scenarios.at(-1)).toMatchObject({
          turns: ["When is my appointment?"],
          checks: "date",
        });
        expect(saved.scenarios[1].turns).toBe("status");
        expect(saved.fixtures.status).toEqual(
          original.definition.scenarios[1].turns,
        );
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

test("review linked turn numbers when removing a caller turn", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  const d = project.definition;
  const first = d.scenarios[0];
  const expectText = "Friday\n  morning";
  d.rubrics.date = [
    { name: "Confirm", kind: "contains", expect: expectText, turn: 2 },
  ];
  first.checks = "date";
  await page.route("**/api/project", (route) =>
    route.fulfill({ json: project }),
  );
  await page.goto("/");
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await btn("Edit").click();
  await expect(page.getByText(expectText, { exact: true })).toHaveCSS(
    "white-space",
    "pre-wrap",
  );
  const remove = btn("Remove turn 1");
  page.once("dialog", (dialog) => dialog.dismiss());
  await remove.click();
  await expect(page.getByLabel("Turn 2", { exact: true })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await remove.click();
  await expect(
    page.getByRole("status").filter({ hasText: "beyond the script" }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toContainText("Turn 2");
  await page
    .getByRole("combobox", { name: "Evaluation rubric" })
    .selectOption("");
  await expect(
    page.getByRole("spinbutton", { name: "Turn", exact: true }),
  ).toHaveValue("1");
});
