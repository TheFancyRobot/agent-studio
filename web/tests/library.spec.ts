import { test, expect } from "@playwright/test";
import { openSections } from "./sections";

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
        await openSections(page);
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
        await openSections(page);
        await page.getByLabel("Name", { exact: true }).fill("Second booking");
        await page.getByLabel("Scenario ID").fill("second");
        await turn.fill("Local draft");
        await fixture.selectOption("+");
        await page.getByLabel("New fixture ID").fill("status");
        await btn("Preview").click();
        const error = dialog.getByRole("heading", { name: /new fixture ID/ });
        await expect(error).toBeFocused();
        await fixture.selectOption("status");
        await expect(error).toHaveCount(0);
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
  await remove.click();
  const review = page.getByRole("dialog", { name: "Remove turn 1?" });
  await expect(review).toContainText("Confirm · Turn 2");
  await page.keyboard.press("Escape");
  await expect(remove).toBeFocused();
  await expect(page.getByLabel("Turn 2", { exact: true })).toBeVisible();
  await remove.click();
  await btn("Apply removal").click();
  await expect(review).toBeVisible();
  await review.getByRole("checkbox", { name: /Keep shared/ }).check();
  await btn("Apply removal").click();
  await expect(
    page.getByRole("status").filter({ hasText: "beyond the script" }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toContainText("Turn 2");
  await page
    .getByRole("combobox", { name: "Evaluation rubric" })
    .selectOption("");
  await openSections(page);
  await expect(
    page.getByRole("spinbutton", { name: "Turn", exact: true }),
  ).toHaveValue("1");
});

test("deleting the first line requires a decision for each lost check and interruption", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  const first = project.definition.scenarios[0];
  first.interrupt = { turn: 2, after_ms: 150 };
  first.checks.push({
    name: "Caller follow-up",
    kind: "contains",
    expect: "Thursday",
    turn: 3,
  });
  await page.route("**/api/project", (route) =>
    route.fulfill({ json: project }),
  );
  await page.goto("/");
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await btn("Edit").click();
  await btn("Remove turn 1").press("Enter");
  const review = page.getByRole("dialog", { name: "Remove turn 1?" });
  await expect(review).toContainText("Confirm the requested day · Turn 2 → 1");
  await btn("Apply removal").click();
  const orphan = review.getByLabel("Ask for a new day");
  await expect(orphan).toBeFocused();
  await orphan.selectOption("any");
  await btn("Apply removal").click();
  const cut = review.getByLabel("Interruption");
  await expect(cut).toBeFocused();
  await cut.selectOption("remove");
  await btn("Apply removal").click();
  await expect(page.getByLabel("Turn 1", { exact: true })).toBeFocused();
  await openSections(page);
  await expect(page.getByLabel("Turn 1", { exact: true })).toHaveValue(
    "Friday morning, please.",
  );
  const scopes = page.getByRole("spinbutton", { name: "Turn", exact: true });
  for (const [i, value] of ["", "", "1", "3"].entries())
    await expect(scopes.nth(i)).toHaveValue(value);
  await expect(page.getByLabel("Interrupt the agent")).toHaveCount(0);
  await btn("Preview").click();
  await expect(
    page.getByRole("dialog", { name: "Preview changes" }),
  ).toContainText("Caller follow-up");
});

test("resolve deleted middle and final turns without shifting later checks onto the wrong line", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  const first = project.definition.scenarios[0];
  first.turns.push("Final line");
  first.interrupt = { turn: 2, after_ms: 150 };
  first.checks.push({
    name: "Final check",
    kind: "contains",
    expect: "Thursday",
    turn: 3,
  });
  await page.route("**/api/project", (route) =>
    route.fulfill({ json: project }),
  );
  await page.goto("/");
  const btn = (name: string) => page.getByRole("button", { name, exact: true });
  await btn("Edit").click();
  await btn("Remove turn 2").click();
  const review = page.getByRole("dialog", { name: "Remove turn 2?" });
  await review.getByLabel("Confirm the requested day").selectOption("1");
  await review.getByLabel("Interruption").selectOption("2");
  await btn("Apply removal").click();
  await openSections(page);
  const scopes = page.getByRole("spinbutton", { name: "Turn", exact: true });
  await expect(scopes.nth(2)).toHaveValue("1");
  await expect(scopes.nth(3)).toHaveValue("2");
  await expect(page.getByLabel("Interrupting turn")).toHaveValue("2");
  await expect(page.getByLabel("Delay (ms)")).toHaveValue("150");
  await btn("Remove turn 2").click();
  await review.getByLabel("Final check").selectOption("remove");
  await review.getByLabel("Interruption").selectOption("remove");
  await btn("Apply removal").click();
  await expect(scopes).toHaveCount(3);
  await expect(page.getByLabel("Turn 2", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Turn 1", { exact: true })).toBeFocused();
});

test("a focused turn stays visible when the open editor rotates", async ({
  page,
}) => {
  const portrait = { width: 375, height: 667 };
  await page.setViewportSize(portrait);
  await page.goto("/");
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const turn = page.getByLabel("Turn 2", { exact: true });
  for (const errors of [false, true]) {
    if (errors) {
      await page.setViewportSize(portrait);
      await page.getByLabel("Name", { exact: true }).fill("");
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(
        page.getByRole("group", { name: "Correct these fields" }),
      ).toBeVisible();
    }
    await turn.focus();
    await expect(turn).toBeInViewport({ ratio: 1 });
    await page.setViewportSize({ width: 667, height: 375 });
    await expect(turn).toBeFocused();
    await expect(turn).toBeInViewport({ ratio: 1 });
  }
});

for (const [width, height, colorScheme] of [
  [375, 667, "dark"],
  [667, 375, "light"],
] as const) {
  test(
    "focused editor fields clear both bars at " + width + "px",
    async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme });
      await page.goto("/");
      await page.getByRole("button", { name: "Edit", exact: true }).click();
      const dialog = page.getByRole("dialog");
      const close = dialog.getByRole("button", { name: "Close" });
      const save = dialog.getByRole("button", { name: "Save changes" });
      const walk = async (reverse: boolean) => {
        await (reverse ? save : close).focus();
        for (let i = 0; i < 70; i++) {
          await page.keyboard.press(reverse ? "Shift+Tab" : "Tab");
          if (
            await (reverse ? close : save).evaluate(
              (e) => document.activeElement === e,
            )
          )
            return;
          const covered = await dialog.evaluate((el) => {
            const current = document.activeElement!;
            const top = el.firstElementChild!,
              bottom = el.lastElementChild!;
            if (top.contains(current) || bottom.contains(current)) return null;
            const r = current.getBoundingClientRect();
            // The 2px focus outline sits 2px outside each control.
            return r.top - 4 >= top.getBoundingClientRect().bottom &&
              r.bottom + 4 <= bottom.getBoundingClientRect().top
              ? null
              : current.outerHTML;
          });
          expect(covered).toBeNull();
        }
        throw new Error("Did not reach the opposite end of the editor");
      };
      await walk(false);
      await dialog.getByLabel("Name", { exact: true }).fill("");
      await dialog.getByLabel("Turn 1", { exact: true }).fill("");
      await dialog.getByLabel("Turn 2", { exact: true }).fill("");
      await save.click();
      await expect(
        dialog.getByRole("group", { name: "Correct these fields" }),
      ).toBeVisible();
      await walk(true);
      await walk(false);
    },
  );
}

test("reuse a versioned caller profile across scenarios", async ({
  page,
  request,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 320, height: 780 });
  const before = (await (await request.get("/api/runs")).json()).length;
  const read = async () => (await request.get("/api/project")).json();
  const original = await read();
  try {
    const definition = structuredClone(original.definition);
    definition.scenarios[0].max_turns = 11;
    await expect(
      await request.put("/api/project", {
        data: { revision: original.revision, definition },
      }),
    ).toBeOK();
    await page.goto("/");
    await page
      .getByRole("button", { name: "Edit", exact: true })
      .press("Enter");
    await openSections(page);
    let editor = page.getByRole("dialog");
    await editor
      .getByRole("combobox", { name: "Caller profile", exact: true })
      .selectOption("+");
    await editor.getByLabel("New caller profile ID").fill("booking-correction");
    await editor
      .getByRole("combobox", { name: "Caller behavior" })
      .selectOption("correction");
    await editor
      .getByLabel("Caller goal")
      .fill("Correct the requested appointment day.");
    await editor.getByLabel("Caller turn limit").fill("3");
    await editor
      .getByRole("button", { name: "Preview", exact: true })
      .press("Enter");
    await expect(
      editor.getByText("Changed caller profiles · booking-correction"),
    ).toBeVisible();
    await editor
      .getByRole("button", { name: "Save changes", exact: true })
      .press("Enter");
    await expect(editor).toHaveCount(0);
    const initial = await (await request.get("/api/project")).json();
    expect(initial.definition.scenarios[0].max_turns).toBe(11);
    const ids = initial.definition.scenarios.map(
      (scenario: { id: string }) => scenario.id,
    );
    expect(initial.resolved_callers[ids[0]]).toMatchObject({
      max_turns: 3,
      caller_profile_revision: expect.stringMatching(/^[a-f0-9]{64}$/),
    });
    const nextName = initial.definition.scenarios[1].name;
    await page
      .getByRole("button", { name: "Toggle navigation" })
      .press("Enter");
    await page
      .getByRole("button", { name: nextName, exact: true })
      .press("Enter");
    await page
      .getByRole("button", { name: "Edit", exact: true })
      .press("Enter");
    await openSections(page);
    editor = page.getByRole("dialog");
    await editor
      .getByRole("combobox", { name: "Caller profile", exact: true })
      .selectOption("booking-correction");
    await expect(
      editor.getByText(
        /Correct the requested appointment day.*up to 3 caller turns/,
      ),
    ).toBeVisible();
    await editor
      .getByRole("button", { name: "Preview", exact: true })
      .press("Enter");
    await expect(editor.getByText(/Caller profile changed/)).toBeVisible();
    await editor
      .getByRole("button", { name: "Save changes", exact: true })
      .press("Enter");
    await expect(editor).toHaveCount(0);
    const final = await (await request.get("/api/project")).json();
    expect(final.resolved_callers[ids[0]]).toEqual(
      final.resolved_callers[ids[1]],
    );
    expect((await (await request.get("/api/runs")).json()).length).toBe(before);
  } finally {
    await expect(
      await request.put("/api/project", {
        data: { revision: (await read()).revision, source: original.source },
      }),
    ).toBeOK();
  }
});
