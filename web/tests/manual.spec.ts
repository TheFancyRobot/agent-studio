import { test, expect } from "@playwright/test";
import { openSections } from "./sections";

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
        await openSections(page);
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

test("saving one manual judgment preserves the other open draft", async ({
  page,
  request,
}) => {
  const read = async () => (await request.get("/api/project")).json();
  const p = await read();
  const scenario = p.definition.scenarios.find(
    (s: { id: string }) => s.id === "confirm",
  );
  scenario.checks = ["Date", "Time"].map((name) => ({
    kind: "manual",
    name,
    expect: "Verify " + name,
  }));
  try {
    expect(
      (
        await request.put("/api/project", {
          data: { revision: p.revision, definition: p.definition },
        })
      ).ok(),
    ).toBeTruthy();
    const { ids } = await (
      await request.post("/api/runs", { data: { selection: "confirm" } })
    ).json();
    await page.goto("/#" + ids[0]);
    const forms = page.locator("details").filter({
      has: page.getByRole("button", {
        name: "Save judgment",
        includeHidden: true,
      }),
    });
    const date = forms.nth(0);
    const time = forms.nth(1);
    for (const [i, form] of [date, time].entries()) {
      await form.locator("summary").press("Enter");
      await form.getByLabel("Decision").selectOption(i ? "fail" : "pass");
      await form.getByLabel("Supporting event").selectOption("2");
      await form
        .getByLabel("Reason")
        .fill(i ? "Missing time zone" : "Correct date");
    }
    const save = (form: typeof date) =>
      form.getByRole("button", { name: "Save judgment" }).press("Enter");
    await save(date);
    const version = page.getByLabel("Grading version");
    await expect(version).toHaveValue("1");
    await expect(time.getByLabel("Reason")).toBeVisible();
    await expect(time.getByLabel("Reason")).toHaveValue("Missing time zone");
    await expect(time.getByLabel("Decision")).toHaveValue("fail");
    await expect(time.getByLabel("Supporting event")).toHaveValue("2");
    await expect(date.locator("textarea")).toHaveValue("");
    await save(time);
    await expect(version).toHaveValue("2");
    await expect(
      page.getByRole("button", { name: /Time Missing time zone/ }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: /Date Correct date/ }),
    ).toBeVisible();
  } finally {
    expect(
      (
        await request.put("/api/project", {
          data: { revision: (await read()).revision, source: p.source },
        })
      ).ok(),
    ).toBeTruthy();
  }
});
