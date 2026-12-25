import { expect, test, type Page } from "@playwright/test";

const id = "a".repeat(32);
const catalog = {
  scenarios: ["sample"],
  suites: {},
  version: 7,
  revision: "c".repeat(64),
};
const session = {
  org: "north",
  label: "alice",
  context: "first",
  jobs: true,
  catalog: true,
  scopes: [
    ["demo", "dev"],
    ["demo", "prod"],
  ],
};
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

test.beforeEach(async ({ page }) => {
  await page.route("https://studio.test/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/" || path.startsWith("/assets/"))
      return route.fulfill({
        path:
          "../src/agent_studio/static" + (path === "/" ? "/team.html" : path),
      });
    if (path === "/session") return route.fulfill({ json: session });
    if (path.startsWith("/catalog/")) return route.fulfill({ json: catalog });
    if (path.endsWith("/recent"))
      return route.fulfill({
        json: { can_start: true, can_read: false, can_cancel: false, jobs: [] },
      });
    return route.abort();
  });
});

test("recover after cancelling a prompt or losing the enrollment reply", async ({
  page,
}) => {
  await page.route("**/session", (route) => route.fulfill({ body: "null" }));
  await page.route("**/begin", (route) => route.fulfill({ json: {} }));
  await page.addInitScript(() => {
    PublicKeyCredential.parseCreationOptionsFromJSON = () =>
      ({}) as PublicKeyCredentialCreationOptions;
    let first = true;
    Object.defineProperty(navigator.credentials, "create", {
      value: async () => {
        if (first) {
          first = false;
          throw new DOMException("Cancelled", "NotAllowedError");
        }
        return {};
      },
    });
  });
  await page.goto("https://studio.test");
  await page.getByText("Can’t use your passkey?").press("Enter");
  await expect(page.getByText(/backup passkey/)).toBeVisible();
  await button(page, "Use an invitation code").click();
  const field = page.getByLabel("Invitation code");
  await field.fill("demo");
  await field.press("Enter");
  await expect(page.getByRole("alert")).toContainText("cancelled");
  await field.press("Enter");
  await expect(page.getByRole("alert")).toContainText("Sign in first");
  await expect(field).toHaveCount(0);
  await expect(button(page, "Sign in with a passkey")).toBeEnabled();
});

for (const change of [
  "user",
  "start",
  "scope",
  "session",
  "offline",
  "new request",
]) {
  test(
    "submit-only retry stays in scope until change of " + change,
    async ({ page }) => {
      const attempts: string[] = [];
      await page.route("**/submit", (route) => {
        attempts.push(route.request().url());
        return route.abort();
      });
      await page.goto("https://studio.test");
      const details = button(page, "Details for demo / dev");
      const retry = button(page, "Retry same request");
      await details.click();
      await page.getByLabel("Scenario or suite").selectOption("sample");
      await button(page, "Queue test").press("Enter");
      await expect(page.getByRole("alert")).toContainText(
        "Submission unconfirmed",
      );
      await details.click();
      await button(page, "Details for demo / prod").click();
      await expect(button(page, "Queue test")).toBeDisabled();
      await details.click();
      await expect(retry).toBeEnabled();
      if (change === "new request") {
        await button(page, "New request").click();
        await expect(page.getByText(/could run twice/)).toBeVisible();
        await page.getByLabel("Scenario or suite").selectOption("sample");
        await button(page, "Queue test").click();
        await expect(page.getByRole("alert")).toBeVisible();
        expect(attempts).toHaveLength(2);
        expect(attempts[1]).not.toBe(attempts[0]);
        return;
      }
      if (change === "offline") {
        await page
          .context()
          .grantPermissions(["clipboard-read", "clipboard-write"]);
        await button(page, "Copy unconfirmed receipt").press("Enter");
        await expect(page.getByText("Copied", { exact: true })).toBeVisible();
        const copy = await page.evaluate(() => navigator.clipboard.readText());
        expect(copy).toContain(
          "north / demo / dev · sample · v7 · Submission unconfirmed · " +
            attempts[0].split("/").at(-2),
        );
        expect(copy).toContain("before approving or retrying");
        expect(copy).not.toContain(catalog.revision);
        await page.route("**/session", (r) => r.abort(), { times: 1 });
        await button(page, "Refresh access").click();
        await expect(details).toHaveCount(0);
        await button(page, "Retry").click();
        await details.click();
        await retry.click();
        await expect(page.getByRole("alert")).toBeVisible();
        expect(attempts).toEqual([attempts[0], attempts[0]]);
        return;
      }
      if (change === "user" || change === "session") {
        await page.route("**/session", (route) =>
          route.fulfill({
            body:
              change === "user"
                ? JSON.stringify({ ...session, label: "bob", context: "other" })
                : "null",
          }),
        );
        await button(page, "Refresh access").click();
        if (change === "session") {
          await expect(page.getByText(/Session ended/)).toBeVisible();
          return;
        }
        await expect(page.getByText("bob@north")).toBeVisible();
      } else {
        await page.route(
          "**/recent",
          (route) =>
            route.fulfill(
              change === "start"
                ? {
                    json: {
                      can_start: false,
                      can_read: false,
                      can_cancel: false,
                      jobs: [],
                    },
                  }
                : { status: 404 },
            ),
          { times: 1 },
        );
        await button(page, "Refresh queue").click();
        if (change === "scope") {
          await expect(page.getByText(/Project unavailable/)).toBeVisible();
          await expect(page.getByText(catalog.revision)).toHaveCount(0);
        } else await expect(button(page, "Refresh queue")).toBeEnabled();
        await details.click();
      }
      await details.click();
      await expect(button(page, "Queue test")).toBeDisabled();
      await expect(page.getByText(/Request ID/)).toHaveCount(0);
    },
  );
}

test("review an older job by ID before a worker wins the race", async ({
  page,
}) => {
  let cancels = 0;
  await page.route("**/recent", (route) =>
    route.fulfill({ json: { can_read: true, can_cancel: true, jobs: [] } }),
  );
  await page.route("**/status", (route) =>
    route.fulfill({
      json: {
        id,
        state: cancels ? "running" : "queued",
        version: 4,
        selection: "older",
      },
    }),
  );
  await page.route("**/cancel", (route) => {
    cancels++;
    return route.fulfill({ status: 404 });
  });
  await page.goto("https://studio.test");
  await button(page, "Details for demo / dev").click();
  await page.getByText("Find a job by ID").press("Enter");
  const field = page.getByLabel("Job ID");
  await field.fill("a");
  await expect(page.getByText(/full job UUID/)).toHaveCount(0);
  await field.press("Tab");
  await expect(page.getByText(/full job UUID/)).toBeVisible();
  await field.fill(id);
  const find = page.getByText("Find a job by ID");
  const notice = page
    .getByRole("region", { name: "Team queue" })
    .locator('[aria-live="polite"]');
  async function delayedLookup(state: string, next: string) {
    const refresh = Promise.withResolvers<void>();
    await page.route(
      "**/recent",
      async (route) => {
        await refresh.promise;
        await route.fallback();
      },
      { times: 1 },
    );
    const refreshing = page.waitForRequest("**/recent");
    await button(page, "Check by ID").click();
    await refreshing;
    await find.focus();
    await expect(notice).toBeEmpty();
    await expect(page.getByText(/older · v4/)).toHaveCount(0);
    refresh.resolve();
    const name = "older · v4 · Job " + state;
    const receipt = page.getByRole("region", { name });
    await expect(receipt.getByText(next, { exact: true })).toBeVisible();
    await expect(find).toBeFocused();
    await expect(notice).toHaveText(name + ". " + next);
  }
  await delayedLookup(
    "queued",
    "Ask the operator to check for a scheduled approval before starting this job.",
  );
  const confirm = button(page, "Confirm cancellation");
  await expect(confirm).toBeVisible();
  expect(cancels).toBe(0);
  await field.fill("b".repeat(32));
  await expect(confirm).toHaveCount(0);
  await expect(notice).toBeEmpty();
  await field.fill(id);
  await field.press("Enter");
  await confirm.press("Enter");
  await expect(page.getByRole("alert")).toContainText("already running");
  await delayedLookup(
    "running",
    "Worker approved and claimed this job. Check again for results.",
  );
  await expect(confirm).toHaveCount(0);
  expect(cancels).toBe(1);
  await page.route("**/recent", (route) =>
    route.fulfill({ json: { can_read: false, can_cancel: true, jobs: [] } }),
  );
  await button(page, "Check by ID").press("Enter");
  await expect(button(page, "Review cancellation")).toBeEnabled();
  await expect(page.getByText(/older · v4/)).toHaveCount(0);
  await expect(button(page, "Copy receipt")).toHaveCount(0);
});

test("submit-only handoff contains the original scope and no private data", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const submitted: string[] = [];
  await page.route("**/submit", (route) => {
    submitted.push(route.request().postDataJSON().selection);
    expect(route.request().headers()["x-studio-context"]).toBe("first");
    return route.fulfill({ json: { id, state: "accepted", version: 7 } });
  });
  await page.goto("https://studio.test");
  const details = button(page, "Details for demo / dev");
  await details.click();
  const selection = page.getByLabel("Scenario or suite");
  await expect(selection).toHaveAttribute("aria-required", "true");
  await expect(button(page, "Queue test")).toBeDisabled();
  await selection.evaluate((el: HTMLSelectElement) => el.form!.requestSubmit());
  await selection.selectOption("sample");
  await button(page, "Queue test").click();
  const receipt = page.getByRole("region", {
    name: "sample · v7 · Job accepted",
  });
  await expect(receipt).toBeFocused();
  expect(submitted).toEqual(["sample"]);
  await expect(selection).toHaveValue("");
  await expect(selection).toBeEnabled();
  await expect(selection.and(page.locator(":invalid"))).toHaveCount(0);
  await expect(
    page
      .getByRole("region", { name: "Team queue" })
      .locator('[aria-live="polite"]'),
  ).toBeEmpty();
  await expect(receipt).toHaveAccessibleDescription(
    /^north \/ demo \/ dev Ask the operator/,
  );
  await button(page, "Copy receipt").press("Enter");
  await expect(page.getByText("Copied", { exact: true })).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toMatch(
    /^north \/ demo \/ dev · sample · v7 · Job accepted · a{32} · Ask the operator/,
  );
  expect(copied).not.toMatch(/alice|first|cccccc/);
  await page.reload();
  await details.click();
  await expect(button(page, "Queue test")).toBeDisabled();
  await expect(page.getByText(id)).toHaveCount(0);
});

test("sign-out in another tab clears open details", async ({
  page,
  context,
}) => {
  await page.goto("https://studio.test");
  await button(page, "Details for demo / dev").click();
  await expect(page.getByLabel("Scenario or suite")).toBeEnabled();
  const refresh = Promise.withResolvers<void>();
  await page.route("**/session", async (r) => {
    await refresh.promise;
    await r.fulfill({ json: session });
  });
  await button(page, "Refresh access").click();
  const other = await context.newPage();
  await other.route("https://studio.test/", (r) =>
    r.fulfill({ body: "<html/>", contentType: "text/html" }),
  );
  await other.goto("https://studio.test");
  await other.evaluate(() =>
    new BroadcastChannel("studio-team").postMessage("changed"),
  );
  await expect(page.getByText(/Sign-in changed/)).toBeVisible();
  refresh.resolve();
  await expect(button(page, "Retry")).toBeEnabled();
  await expect(button(page, "Sign out")).toBeDisabled();
  await expect(page.getByText(/alice@north/)).toHaveCount(0);
  await expect(page.getByLabel("Scenario or suite")).toHaveCount(0);
});

test("an expired cookie during sign-out offers a session check", async ({
  page,
}) => {
  await page.route("**/sign-out", (route) => route.fulfill({ status: 401 }));
  await page.goto("https://studio.test");
  await expect(button(page, "Details for demo / dev")).toBeEnabled();
  await page.route("**/session", (route) => route.fulfill({ body: "null" }));
  await button(page, "Sign out").press("Enter");
  await expect(page.getByRole("alert")).toContainText("Sign-out unconfirmed");
  await expect(page.getByText("Signed out.")).toHaveCount(0);
  await expect(page.getByRole("alert")).toContainText("Retry");
  await expect(button(page, "Sign out")).toBeDisabled();
  await expect(page.getByText("alice@north")).toHaveCount(0);
  await button(page, "Retry").press("Enter");
  await expect(button(page, "Sign in with a passkey")).toBeEnabled();
});

test("retry verifies the replacement account before enabling sign-out", async ({
  page,
}) => {
  const sent: string[] = [];
  await page.route("**/sign-out", (route) => {
    sent.push(route.request().headers()["x-studio-context"]);
    return route.fulfill({ status: sent.length === 1 ? 401 : 200, json: true });
  });
  await page.goto("https://studio.test");
  const logout = button(page, "Sign out");
  await expect(page.getByText("alice@north")).toBeVisible();
  await page.route("**/session", (route) => route.abort(), { times: 1 });
  await button(page, "Refresh access").click();
  await expect(button(page, "Retry")).toBeVisible();
  await page.route("**/session", (route) =>
    route.fulfill({
      json: { ...session, label: "bob", context: "replacement" },
    }),
  );
  await logout.click();
  await expect(button(page, "Retry")).toBeEnabled();
  await expect(logout).toBeDisabled();
  await button(page, "Retry").click();
  await expect(page.getByText("bob@north")).toBeVisible();
  expect(sent).toEqual(["first"]);
  await logout.click();
  await expect(button(page, "Sign in with a passkey")).toBeEnabled();
  await expect(page.getByText("Signed out.")).toHaveAttribute(
    "aria-live",
    "polite",
  );
  expect(sent).toEqual(["first", "replacement"]);
});
