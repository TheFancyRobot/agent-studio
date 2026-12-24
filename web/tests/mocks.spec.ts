import { test, expect } from "@playwright/test";
import { openSections } from "./sections";

for (const theme of ["light", "dark"] as const) {
  test("edit and run mock responses in " + theme, async ({ page, request }) => {
    const original = await (await request.get("/api/project")).json();
    const btn = (name: string) =>
      page.getByRole("button", { name, exact: true });
    try {
      await page.emulateMedia({ colorScheme: theme });
      if (theme === "dark")
        await page.setViewportSize({ width: 360, height: 800 });
      await page.goto("/");
      await btn("Edit").press("Enter");
      await openSections(page);
      await page.getByLabel("Mock tool responses").press("Space");
      const input = page.getByLabel("Responses (JSON)");
      await input.fill("{");
      await btn("Save changes").click();
      await expect(page.getByRole("alert")).toContainText("valid JSON");
      for (const unsafe of ["9007199254740993", "-9007199254740992", "1e400"]) {
        await input.fill(`{"reschedule":{"nested":[{"id":${unsafe}}]}}`);
        await btn("Save changes").press("Enter");
        await expect(page.getByRole("alert")).toContainText("safe integer");
        await expect(input).toBeFocused();
        await expect(input).toHaveValue(new RegExp(unsafe));
      }
      await input.fill(
        JSON.stringify(
          {
            reschedule: {
              saved: false,
              reason: "slot unavailable",
              id: "9007199254740993",
            },
          },
          null,
          2,
        ),
      );
      await expect(page.getByRole("alert")).toHaveCount(0);
      await input.focus();
      await input.scrollIntoViewIfNeeded();
      const dialog = page.getByRole("dialog");
      expect(
        await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
      ).toBe(true);
      await page.screenshot({ path: "test-results/mocks-" + theme + ".png" });
      await btn("Save changes").click();
      await expect(page.getByText("Mock responses · reschedule")).toBeVisible();
      await btn("Edit").click();
      await expect(input).toHaveValue(/"9007199254740993"/);
      await btn("Save changes").click();
      await expect(dialog).toBeHidden();
      const target = page.getByRole("combobox", {
        name: "Target",
        exact: true,
      });
      if (original.targets.pipecat) {
        await target.selectOption("pipecat");
        await expect(target).toHaveValue("pipecat");
        await expect(btn("Run test")).toBeDisabled();
        await expect(page.getByText(/cannot apply these mock/)).toBeVisible();
      }
      await target.selectOption("demo-fixed");
      await btn("Run test").click();
      await expect(
        page.getByText(/I couldn't save that appointment/).first(),
      ).toBeVisible();
      await expect(page.getByText(/slot unavailable/).first()).toBeAttached();
    } finally {
      const current = await (await request.get("/api/project")).json();
      expect(
        (
          await request.put("/api/project", {
            data: { source: original.source, revision: current.revision },
          })
        ).ok(),
      ).toBe(true);
    }
  });
}

test("preview frozen context and inspect a single mocked decision", async ({
  page,
  request,
}) => {
  const read = async () => (await request.get("/api/project")).json();
  const original = await read();
  const spec = original.definition.scenarios[0];
  spec.decision_prefix = [
    { role: "caller", text: "Friday please." },
    { role: "agent", text: "Should I confirm Friday?" },
  ];
  spec.turns = ["Yes please."];
  spec.target = "demo-fixed";
  spec.mocks = { reschedule: { saved: true, day: "Friday" } };
  spec.checks = [
    {
      name: "Do not cancel",
      kind: "forbidden_tool",
      tool: "cancel",
      expect: "absent",
    },
  ];
  const count = async () =>
    (await (await request.get("/api/runs")).json()).length;
  const before = await count();
  await expect(
    await request.put("/api/project", {
      data: { revision: original.revision, definition: original.definition },
    }),
  ).toBeOK();
  try {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.setViewportSize({ width: 320, height: 780 });
    await page.goto("/");
    const context = page.getByText("Decision context · 2 recorded messages");
    await context.press("Enter");
    await expect(page.getByText("Should I confirm Friday?")).toBeVisible();
    expect(await count()).toBe(before);
    await page
      .getByRole("button", { name: "Run test", exact: true })
      .press("Enter");
    await expect(
      page.getByRole("button", { name: "Set up rerun", exact: true }),
    ).toBeVisible();
    expect(await count()).toBe(before + 1);
    const id = new URL(page.url()).hash.slice(1);
    const saved = await (await request.get("/api/runs/" + id)).json();
    expect(saved.verdict).toBe("pass");
    expect(
      saved.attempts[0].events.filter(
        (event: { kind: string }) => event.kind === "caller",
      ),
    ).toMatchObject([{ text: "Yes please.", turn: 1 }]);
    await context.press("Enter");
    await expect(page.getByText("Should I confirm Friday?")).toBeVisible();
  } finally {
    await expect(
      await request.put("/api/project", {
        data: { revision: (await read()).revision, source: original.source },
      }),
    ).toBeOK();
  }
});
