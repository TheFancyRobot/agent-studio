import { test, expect } from "@playwright/test";
import { openSections } from "./sections";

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
        await openSections(page);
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

test("single rejudge confirms current recipients and guards the reviewed settings", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const path = "/api/runs/" + ids[0];
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBe(false);
  project.evaluator = { model: "evaluator:current", version: "1.2.3" };
  project.definition.scenarios[1].checks = [
    { kind: "evaluator", name: "Current rule", expect: "1" },
  ];
  await page.route("**/api/project", (route) =>
    route.fulfill({ json: project }),
  );
  let sends = 0;
  await page.route("**/rejudge", (route) => {
    sends++;
    return route.fulfill({
      status: 422,
      json: { detail: "Grading settings changed." },
    });
  });
  await page.goto("/#" + ids[0]);
  const btn = page.getByRole("button", { name: "Rejudge", exact: true });
  let shown = "";
  page.once("dialog", (d) => {
    shown = d.message();
    return d.dismiss();
  });
  await btn.click();
  expect(shown).toContain("evaluator:current · 1.2.3");
  expect(shown).toContain("tool data");
  expect(sends).toBe(0);
  const pending = page.waitForRequest("**/rejudge");
  page.once("dialog", (d) => d.accept());
  await btn.click();
  expect((await pending).postDataJSON()).toEqual({
    revision: project.rejudge_revision,
  });
  await expect(page.getByRole("alert")).toContainText(
    "Grading settings changed",
  );
  expect(sends).toBe(1);
});
