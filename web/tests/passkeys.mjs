import { chromium, expect } from "@playwright/test";
import { readFileSync } from "node:fs";

const [url, file] = process.argv.slice(2);
const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    ignoreHTTPSErrors: true,
    viewport: { width: 360, height: 760 },
    colorScheme: "dark",
  });
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send(
    "WebAuthn.addVirtualAuthenticator",
    {
      options: {
        protocol: "ctap2",
        transport: "internal",
        hasResidentKey: true,
        hasUserVerification: true,
        isUserVerified: true,
        automaticPresenceSimulation: true,
      },
    },
  );
  await page.goto(url);
  const logo = page.locator("main img");
  await logo.evaluate((image) => image.decode());
  await expect(page.locator('link[rel="icon"]')).toHaveAttribute(
    "href",
    await logo.getAttribute("src"),
  );
  const button = (name) => page.getByRole("button", { name });
  const login = button("Sign in with a passkey");
  await expect(login).toBeEnabled();
  await page.keyboard.press("Tab");
  await expect(login).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  const field = page.getByLabel("Invitation code");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "night");
  await expect(page.locator("#hint")).toHaveCSS("color", "rgb(167, 184, 197)");
  await field.fill("invalid");
  await field.press("Enter");
  await expect(page.getByRole("alert")).toContainText("invitation code");
  const lost = process.argv[4] !== "empty";
  if (lost)
    await page.route(
      "**/finish",
      async (route) => {
        expect((await route.fetch()).ok()).toBeTruthy();
        await route.abort();
      },
      { times: 1 },
    );
  await field.fill(readFileSync(file, "utf8"));
  await field.press("Enter");
  if (lost) {
    await expect(page.getByRole("alert")).toContainText("Sign in first");
    await expect(field).toHaveCount(0);
    await expect(login).toBeEnabled();
  } else
    await expect(page.getByText(/Passkey saved/)).toHaveAttribute(
      "aria-live",
      "polite",
    );
  const {
    credentials: [{ credentialId }],
  } = await cdp.send("WebAuthn.getCredentials", { authenticatorId });
  const eligibility = (backupEligibility) =>
    cdp.send("WebAuthn.setCredentialProperties", {
      authenticatorId,
      credentialId,
      backupEligibility,
    });
  await eligibility(true);
  await login.click();
  await expect(page.getByRole("alert")).toContainText("verify this passkey");
  await eligibility(false);
  // A changed assertion must not issue a session, even for a known key.
  await page.route(
    "**/finish",
    async (route) => {
      const body = route.request().postDataJSON();
      body.response.signature = "AA";
      await route.continue({ postData: JSON.stringify(body) });
    },
    { times: 1 },
  );
  await login.click();
  await expect(page.getByRole("alert")).toContainText("verify this passkey");
  expect(
    (await page.context().cookies()).some(
      (c) => c.name === "__Host-studio-team",
    ),
  ).toBe(false);
  await login.click();
  await expect(page.getByText("alice@north")).toBeVisible();
  if (process.argv[4] === "empty") {
    await expect(
      page.getByText("Ask your operator to grant project access."),
    ).toBeVisible();
  } else {
    await expect(page.getByRole("listitem")).toHaveCount(1);
    await page.keyboard.press("Tab");
    const details = button("Details for demo / dev");
    await expect(details).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("status")).toHaveText(
      "Version 1 · Scenarios (2)",
    );
    await expect(page.locator("dt")).toHaveText("booking");
    await expect(page.locator("dd")).toHaveText("reschedule, confirm");
    const queue = page.getByRole("region", { name: "Team queue" });
    const select = queue.getByLabel("Scenario or suite");
    // Refresh the open panel, then simulate a new publication at submission.
    await page.route(
      "**/catalog/north/demo/dev",
      async (route) => {
        const latest = await route.fetch();
        await route.fulfill({
          response: latest,
          json: { ...(await latest.json()), version: 0 },
        });
      },
      { times: 1 },
    );
    await select.selectOption("confirm");
    await button("Refresh queue").click();
    await expect(page.getByText("Version 0 · Scenarios (2)")).toBeVisible();
    await expect(select).toHaveValue("");
    await select.selectOption("reschedule");
    await button("Queue test").click();
    await expect(queue.getByRole("alert")).toContainText("Test was not queued");
    await expect(page.getByText("Version 1 · Scenarios (2)")).toBeVisible();
    await expect(select).toBeEnabled();
    await expect(select).toHaveValue("");
    await expect(button("Queue test")).toBeDisabled();

    await select.selectOption("reschedule");
    let original;
    await page.route(
      "**/jobs/**/submit",
      async (route) => {
        original = [route.request().url(), route.request().postDataJSON()];
        const result = await route.fetch();
        expect(result.ok()).toBeTruthy();
        await route.abort();
      },
      { times: 1 },
    );
    await button("Queue test").click();
    await expect(queue.getByRole("alert")).toContainText(
      "Submission unconfirmed",
    );
    await page.route(
      "**/jobs/**/recent",
      (route) =>
        route.fulfill({
          json: {
            can_read: false,
            can_start: true,
            can_cancel: false,
            jobs: [],
          },
        }),
      { times: 1 },
    );
    await details.click();
    await details.click();
    await expect(button("Retry same request")).toBeEnabled();
    await expect(select).toHaveValue("reschedule");
    // Keep an unconfirmed request pinned even if the catalog changes and recent jobs omit it.
    await page.route(
      "**/catalog/north/demo/dev",
      async (route) => {
        const latest = await route.fetch();
        await route.fulfill({
          response: latest,
          json: {
            ...(await latest.json()),
            version: 2,
            scenarios: ["confirm"],
          },
        });
      },
      { times: 1 },
    );
    await page.route(
      "**/jobs/**/recent",
      (route) =>
        route.fulfill({
          json: { can_read: true, can_start: true, can_cancel: true, jobs: [] },
        }),
      { times: 3 },
    );
    await button("Refresh queue").click();
    await expect(page.getByText("Version 2 · Scenarios (1)")).toBeVisible();
    await expect(
      queue.getByText(/An operator reviews version 1/),
    ).toBeVisible();
    await expect(select).toBeDisabled();
    await page.route(
      "**/jobs/**/submit",
      async (route) => {
        expect([route.request().url(), route.request().postDataJSON()]).toEqual(
          original,
        );
        await route.fulfill({
          status: 404,
          json: { detail: "Job unavailable." },
        });
      },
      { times: 1 },
    );
    await button("Retry same request").click();
    await expect(queue.getByRole("alert")).toContainText(
      "Submission unconfirmed",
    );
    await expect(button("Retry same request")).toBeEnabled();
    await expect(select).toBeDisabled();
    const submittedId = original[0].split("/").at(-2);
    await queue.getByText("Find a job by ID").click();
    await queue.getByLabel("Job ID").fill(submittedId);
    await button("Check by ID").click();
    await expect(
      queue.getByRole("region", { name: "Job queued" }),
    ).toBeVisible();
    await expect(button("Retry same request")).toHaveCount(0);
    await queue.getByText("Find a job by ID").click();
    await button("Refresh queue").click();
    const cancel = button(/^Review cancellation for reschedule /);
    await expect(cancel).toHaveCount(1);
    await expect(select).toHaveValue("");
    await cancel.click();
    await expect(
      queue.getByRole("region", { name: "reschedule · v1 · Job queued" }),
    ).toHaveAccessibleDescription(/^north \/ demo \/ dev Ask the operator/);
    await expect(button("Confirm cancellation")).toBeEnabled();
    await button("Confirm cancellation").press("Enter");
    await expect(
      queue.getByRole("region", { name: "Job cancelled" }),
    ).toBeVisible();
    await expect(cancel).toHaveCount(0);
    await queue
      .locator("p")
      .filter({ hasText: "reschedule · v1 · finished" })
      .locator("..")
      .getByRole("button", { name: /Check status/ })
      .click();
    await expect(
      queue.getByText("reschedule · error · inconclusive"),
    ).toBeVisible();
    const caseJob = process.argv[4];
    const checkCases = button("Check status for confirm " + caseJob);
    await expect(checkCases).toBeEnabled();
    await checkCases.press("Enter");
    await expect(
      queue.getByText("case-row-1 · completed · pass"),
    ).toBeVisible();
    await expect(
      queue.getByText("case-row-2 · completed · pass"),
    ).toBeVisible();
    const hidden = queue
      .locator("p")
      .filter({ hasText: "confirm · v1 · finished" });
    await hidden
      .locator("..")
      .filter({ hasNotText: caseJob })
      .getByRole("button", { name: /Check status/ })
      .click();
    await expect(
      queue.getByRole("region", { name: "Job finished" }),
    ).toContainText("No shared summary");
    const finished = queue
      .locator("p")
      .filter({ hasText: "booking · v1 · finished" });
    await expect(finished).toHaveCount(1);
    await finished
      .locator("..")
      .getByRole("button", { name: /Check status/ })
      .click();
    await expect(queue.getByText("confirm · completed · pass")).toBeVisible();
    const lookup = queue.getByLabel("Job ID");
    await queue.getByText("Find a job by ID").click();
    await lookup.fill("../wrong");
    await expect(button("Check by ID")).toBeDisabled();
    await lookup.fill(await finished.locator("..").locator("code").innerText());
    await button("Check by ID").click();
    await expect(queue.getByText("booking on demo-fixed")).toBeVisible();
    await select.selectOption("confirm");
    await button("Queue test").click();
    await expect(
      queue.getByRole("region", { name: "Job accepted" }),
    ).toBeVisible();
    await expect(button("Refresh queue")).toBeEnabled();
    const savedId = await queue
      .getByRole("region", { name: "Job accepted" })
      .locator("code")
      .innerText();
    await page.route(
      "**/jobs/**/recent",
      (route) =>
        route.fulfill({
          json: {
            can_read: false,
            can_start: true,
            can_cancel: true,
            jobs: [],
          },
        }),
      { times: 1 },
    );
    await button("Refresh queue").click();
    await expect(button("Check by ID")).toHaveCount(0);
    await expect(
      queue.getByText(/Ask your operator for evidence access/),
    ).toBeVisible();
    await lookup.fill(savedId);
    const refresh = Promise.withResolvers();
    await page.route(
      "**/jobs/**/recent",
      async (route) => {
        await refresh.promise;
        await route.continue();
      },
      { times: 1 },
    );
    await button("Review cancellation").click();
    const review = queue.locator('[aria-live="polite"]');
    const instruction =
      "north / demo / dev · Verify this ID with the requester. Job details are private.";
    await expect(review).toHaveText(instruction);
    await expect(queue.getByText(savedId, { exact: true })).toBeVisible();
    await expect(button("Confirm cancellation")).toHaveAccessibleDescription(
      instruction,
    );
    await button("Confirm cancellation").click();
    await expect(review).toBeEmpty();
    const cancelled = queue.getByRole("region", {
      name: "Job cancelled",
      exact: true,
    });
    await expect(cancelled).toBeFocused();
    await expect(cancelled).toHaveAccessibleDescription(
      "north / demo / dev No further action needed.",
    );
    await details.focus();
    refresh.resolve();
    await expect(button("Refresh queue")).toBeEnabled();
    await expect(details).toBeFocused();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBe(360);
    await page.keyboard.press("Enter");
    await expect(page.locator("dd")).toHaveCount(0);
    await page.route(
      "**/catalog/**",
      (route) => route.fulfill({ status: 404 }),
      { times: 1 },
    );
    await details.click();
    await expect(page.getByRole("alert")).toContainText("Project unavailable");
    await button("Refresh access").click();
    await expect(details).toHaveAttribute("aria-expanded", "false");
  }
  const cookie = (await page.context().cookies()).find(
    (c) => c.name === "__Host-studio-team",
  );
  expect(cookie).toMatchObject({
    secure: true,
    httpOnly: true,
    sameSite: "Strict",
    path: "/",
  });
  await page.reload();
  await expect(page.getByText("alice@north")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    360,
  );
  await page.route("**/session", (route) => route.abort(), { times: 1 });
  await button("Refresh access").click();
  await expect(button("Retry")).toBeVisible();
  await expect(login).toHaveCount(0);
  await button("Sign out").click();
  await expect(login).toBeEnabled();
  await expect(page.getByText("Signed out.")).toHaveAttribute(
    "aria-live",
    "polite",
  );
  await page.context().addCookies([cookie]);
  await page.reload();
  await expect(login).toBeEnabled();
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "day");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.route("**/session", (route) => route.abort(), { times: 1 });
  await login.click();
  await expect(button("Sign out")).toBeEnabled();
  await button("Retry").click();
  await expect(page.getByText("alice@north")).toBeVisible();
  if (process.argv[4] !== "empty") {
    await button("Details for demo / dev").click();
    await expect(page.locator("code").first()).toHaveText(/^[a-f0-9]{64}$/);
    await expect(button("Refresh queue")).toBeEnabled();
  }
} finally {
  await browser.close();
}
