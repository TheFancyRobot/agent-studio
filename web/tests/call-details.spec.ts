import { test, expect } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test("inspect a late Vapi result in " + theme, async ({ page, request }) => {
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 390, height: 844 });
    const { ids } = await (
      await request.post("/api/runs", { data: { selection: "confirm" } })
    ).json();
    const url = "/api/runs/" + ids[0];
    await expect
      .poll(async () => (await (await request.get(url)).json()).busy)
      .toBeFalsy();
    const run = await (await request.get(url)).json();
    run.target = "vapi-squad-voice.qa";
    run.mode = "audio";
    run.tool_policy = "external";
    run.provenance = { deployment: "vapi-squad-v2" };
    run.attempts[0].deployment_check = {
      observed: "vapi-squad-v3",
      matches: false,
    };
    run.attempts[0].call_id = "fixture-call";
    await page.route("**" + url, (route) => route.fulfill({ json: run }));
    await page.route("**" + url + "/attempts/1/refresh-call", (route) => {
      expect(route.request().method()).toBe("POST");
      const data = {
        status: "ended",
        end_reason: "customer-ended-call",
        checked: "2026-12-20T01:00:00Z",
        cost_usd: 0.0037,
        assistant_sequence: [1, 2, 1],
      };
      run.attempts[0].vapi = data;
      return route.fulfill({ json: data });
    });
    let reads = 0;
    const secret = '<img src=x onerror="alert(1)">' + "x".repeat(240);
    await page.route("**" + url + "/attempts/1/call-outputs", (route) => {
      expect(route.request().method()).toBe("POST");
      if (++reads === 1)
        return route.fulfill({
          json: { json: JSON.stringify({ result: secret }) },
        });
      return route.fulfill({
        status: 400,
        json: { detail: "No structured outputs yet." },
      });
    });
    await page.goto("/#" + ids[0]);
    await page
      .getByRole("button", { name: "Refresh call details" })
      .press("Enter");
    const detail = page.getByRole("region", { name: "Vapi call details" });
    await expect(detail).toContainText("USD 0.0037");
    await expect(detail).toContainText(
      "Assistant 1 → Assistant 2 → Assistant 1",
    );
    await expect(detail).toContainText("customer-ended-call");
    await expect(page.getByText("Deployment · vapi-squad-v2")).toBeVisible();
    await expect(
      page.getByText("Provider version · vapi-squad-v3"),
    ).toBeVisible();
    await expect(
      page.getByText("Differs from reported deployment"),
    ).toBeVisible();
    expect(reads).toBe(0);
    const view = page.getByRole("button", { name: "View structured outputs" });
    await view.press("Enter");
    const dialog = page.getByRole("dialog", {
      name: "Vapi structured outputs",
    });
    const result = dialog.getByRole("group", {
      name: "Structured output JSON",
    });
    await expect(result).toHaveText(JSON.stringify({ result: secret }));
    expect(await dialog.locator("img").count()).toBe(0);
    expect(
      await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth),
    ).toBeTruthy();
    await page.screenshot({ path: "test-results/outputs-" + theme + ".png" });
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(view).toBeFocused();
    await view.press("Enter");
    await expect(dialog.getByRole("alert")).toHaveText(
      "No structured outputs yet.",
    );
    await expect(result).toHaveCount(0);
    expect(reads).toBe(2);
    await dialog.getByRole("button", { name: "Close" }).press("Enter");
    await detail.scrollIntoViewIfNeeded();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
    await page.screenshot({
      path: "test-results/call-details-" + theme + ".png",
    });
  });
}

test("Retell hangup warnings lead to the affected call for readback", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 360, height: 790 });
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const url = "/api/runs/" + ids[0];
  await expect
    .poll(async () => (await (await request.get(url)).json()).busy)
    .toBeFalsy();
  const run = await (await request.get(url)).json();
  run.target = "retell-voice.qa.0123456789abcdef01234567";
  run.mode = "audio";
  run.provenance = { deployment: "retell-v2" };
  run.attempts[0].call_id = "call_previous";
  run.attempts[0].deployment_check = { observed: "retell-v2", matches: true };
  run.attempts.push({
    events: [],
    call_id: "call_mock_retell",
    deployment_check: { observed: "retell-v3", matches: false },
    execution: "cancelled",
  });
  run.execution = "cancelled";
  run.verdict = "inconclusive";
  run.grades = [];
  run.attempts[1].hangup_warning =
    "Could not confirm Retell hangup. Check the call before retrying.";
  await page.route("**" + url, (r) => r.fulfill({ json: run }));
  let refreshes = 0;
  await page.route("**" + url + "/attempts/2/refresh-call", (r) => {
    const data = {
      status: "ended",
      end_reason: "user_hangup",
      checked: "2026-12-24T01:00:00Z",
      cost_usd: 0.031,
    };
    run.attempts[1].retell = data;
    refreshes++;
    return r.fulfill({ json: data });
  });
  await page.goto("/#" + ids[0]);
  const attempts = page.getByRole("combobox", { name: "Attempt", exact: true });
  await expect(attempts).toHaveValue("1");
  await expect(page.getByText("call_mock_retell")).toBeVisible();
  await expect(page.getByText("Deployment · retell-v2")).toBeVisible();
  await expect(page.getByText("Provider version · retell-v3")).toBeVisible();
  await expect(
    page.getByText("Differs from reported deployment"),
  ).toBeVisible();
  await attempts.selectOption("0");
  await expect(page.getByText("call_previous")).toBeVisible();
  await expect(page.getByText("Matches reported deployment")).toBeVisible();
  await expect(page.getByText("Differs from reported deployment")).toHaveCount(
    0,
  );
  await page
    .getByRole("button", { name: "Check hangup on attempt 2" })
    .press("Enter");
  await expect(attempts).toHaveValue("1");
  await expect(page.getByText("Retell call ID")).toBeVisible();
  await expect(
    page.getByRole("alert").filter({ hasText: "confirm Retell hangup" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "View structured outputs" }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "Refresh call details" })
    .press("Enter");
  const card = page.getByRole("region", { name: "Retell call details" });
  await expect(card).toContainText("USD 0.031");
  await expect(card).toContainText("user_hangup");
  await expect(card).not.toContainText("Vapi");
  expect(refreshes).toBe(1);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
});
