import { chromium, expect } from "@playwright/test";
import { readFileSync } from "node:fs";

const [url, tester, reviewer] = process.argv.slice(2);
const browser = await chromium.launch();

async function signIn(file, name, colorScheme) {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    colorScheme,
    viewport: { width: 360, height: 760 },
  });
  const page = await context.newPage();
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  await page.goto(url);
  await page
    .getByRole("button", { name: "Use an invitation code" })
    .press("Enter");
  const input = page.getByLabel("Invitation code");
  await input.fill(readFileSync(file, "utf8"));
  await input.press("Enter");
  await expect(page.getByText(/Passkey saved/)).toHaveAttribute(
    "aria-live",
    "polite",
  );
  await page
    .getByRole("button", { name: "Sign in with a passkey" })
    .press("Enter");
  await expect(page.getByText(name + "@north")).toBeVisible();
  return page;
}

async function results(page) {
  await page
    .getByRole("button", { name: "Details for demo / dev" })
    .press("Enter");
  const queue = page.getByRole("region", { name: "Team queue" });
  const check = queue
    .locator("p")
    .filter({ hasText: "reschedule · v1 · finished" })
    .locator("..")
    .getByRole("button", { name: /Check status/ });
  await expect(check).toBeEnabled();
  await check.press("Enter");
  await expect(
    queue.getByText("reschedule · error · inconclusive"),
  ).toBeVisible();
  const result = queue.getByRole("region", { name: "Job finished" });
  await expect(result).toBeFocused();
  await expect(result).toHaveAccessibleDescription(
    /Review the shared results in Studio\. Human review · No decision/,
  );
  const view = result.getByRole("button", { name: "View shared trace" });
  await expect(result.getByText("Inspect events")).toHaveCount(0);
  await view.press("Enter");
  const trace = result.getByRole("region", { name: "Shared trace" });
  await expect(trace).toContainText("reschedule · attempt 1");
  await expect(result).toBeFocused();
  await trace.getByText("Inspect events").press("Enter");
  await expect(trace.getByText("#1 · turn 1 · caller")).toBeVisible();
  const downloading = page.waitForEvent("download");
  await trace
    .getByRole("button", { name: "Download redacted trace" })
    .press("Enter");
  const file = JSON.parse(
    readFileSync(await (await downloading).path(), "utf8"),
  );
  expect(file).toEqual({
    version: 1,
    scope: "workspace",
    trace: expect.stringMatching(/^[a-f0-9]{32}$/),
    events: [{ id: 1, turn: 1, parent: null, kind: "caller" }],
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    360,
  );
  return check;
}

try {
  const alice = await signIn(tester, "alice", "dark");
  const bob = await signIn(reviewer, "bob", "light");
  const refresh = await results(alice);
  await expect(alice.getByText("Human review · No decision")).toBeVisible();
  await expect(alice.getByText("No reviewer assigned")).toBeVisible();
  await expect(alice.getByLabel("Review outcome")).toHaveCount(0);
  const check = await results(bob);
  await expect(bob.getByLabel("Reviewer account label")).toHaveCount(0);
  await alice.route("**/trace", (route) => route.fulfill({ status: 404 }), {
    times: 1,
  });
  const downloads = [];
  alice.on("download", (file) => downloads.push(file));
  await alice
    .getByRole("button", { name: "Download redacted trace" })
    .press("Enter");
  await expect(alice.getByRole("alert")).toContainText("Trace unavailable");
  await expect(alice.getByText("Inspect events")).toHaveCount(0);
  expect(downloads).toEqual([]);
  await expect(refresh).toBeEnabled();
  await refresh.press("Enter");
  await expect(alice.getByText("Human review · No decision")).toBeVisible();
  await expect(
    alice.getByText("reschedule · error · inconclusive"),
  ).toBeVisible();
  await expect(alice.getByText("Inspect events")).toHaveCount(0);
  const label = alice.getByLabel("Reviewer account label");
  await label.fill("bob");
  await label.press("Enter");
  await expect(alice.getByText("Assigned to bob")).toBeVisible();
  await expect(
    alice.getByRole("region", { name: "Job finished" }),
  ).toBeFocused();
  await expect(
    alice.getByRole("region", { name: "Job finished" }),
  ).toHaveAccessibleDescription(
    /Human review · No decision · Assigned to bob$/,
  );
  await expect(alice.getByText("Human review · No decision")).toBeVisible();
  await check.press("Enter");
  await expect(bob.getByText("Assigned to you")).toBeVisible();
  await expect(bob.getByRole("button", { name: "Unassign" })).toHaveCount(0);
  await expect(bob.getByRole("button", { name: "Queue test" })).toHaveCount(0);
  const other = await bob.context().newPage();
  await other.goto(url);
  const recheck = await results(other);
  const select = bob.getByLabel("Review outcome");
  await select.selectOption("needs_work");
  const save = bob.getByRole("button", { name: "Save review" });
  await save.press("Enter");
  const updated = bob.getByRole("region", { name: "Job finished" });
  await expect(updated).toBeFocused();
  await expect(updated.getByText("Inspect events")).toHaveCount(0);
  await expect(updated).toHaveAccessibleDescription(
    /Human review · Needs work · Assigned to you$/,
  );
  await other.getByLabel("Review outcome").selectOption("pass");
  await other.getByRole("button", { name: "Save review" }).press("Enter");
  await expect(other.getByRole("alert")).toContainText("Check status");
  await expect(recheck).toBeEnabled();
  const pending = Promise.withResolvers();
  await other.route(
    "**/recent",
    async (route) => {
      await pending.promise;
      await route.continue();
    },
    { times: 1 },
  );
  const checking = other.waitForRequest("**/recent");
  await recheck.press("Enter");
  await checking;
  const find = other.getByText("Find a job by ID");
  await find.focus();
  const queue = other.getByRole("region", { name: "Team queue" });
  const notice = queue.locator('[aria-live="polite"]');
  await expect(notice).toBeEmpty();
  pending.resolve();
  await expect(notice).toHaveText(
    "reschedule · v1 · Job finished. Review the shared results in Studio. Human review · Needs work · Assigned to you",
  );
  await expect(find).toBeFocused();
  await expect(
    queue.getByRole("region", { name: "Human review" }),
  ).toContainText("Human review · Needs work");
  await bob.route(
    "**/review",
    async (route) => {
      expect((await route.fetch()).ok()).toBe(true);
      await route.abort();
    },
    { times: 1 },
  );
  await select.selectOption("pass");
  await save.press("Enter");
  await expect(bob.getByRole("alert")).toContainText("Review unconfirmed");
  await bob.getByRole("button", { name: "Refresh queue" }).press("Enter");
  await expect(check).toBeEnabled();
  await check.press("Enter");
  await expect(refresh).toBeEnabled();
  await refresh.press("Enter");
  for (const page of [alice, bob]) {
    await expect(page.getByText("Human review · Pass")).toBeVisible();
    await expect(
      page.getByText("reschedule · error · inconclusive"),
    ).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBe(360);
  }
  await alice.evaluate(() => {
    navigator.clipboard.writeText = async (value) => {
      window.receipt = value;
    };
  });
  await alice.getByRole("button", { name: "Copy receipt" }).press("Enter");
  expect(await alice.evaluate(() => window.receipt)).toMatch(
    /^north \/ demo \/ dev · reschedule · v1 · Job finished · [a-f0-9]{32} · Review the shared results in Studio\.$/,
  );
  await select.selectOption("cleared");
  await save.press("Enter");
  await expect(bob.getByText("Human review · Cleared")).toBeVisible();
  await refresh.press("Enter");
  await expect(alice.getByText("Human review · Cleared")).toBeVisible();
  await expect(alice.getByText("Assigned to bob")).toBeVisible();
  await alice.route(
    "**/assign",
    async (route) => {
      expect((await route.fetch()).ok()).toBe(true);
      await route.abort();
    },
    { times: 1 },
  );
  await alice.getByRole("button", { name: "Unassign" }).press("Enter");
  await expect(alice.getByRole("alert")).toContainText(
    "Assignment unconfirmed",
  );
  await alice.getByRole("button", { name: "Refresh queue" }).press("Enter");
  await expect(refresh).toBeEnabled();
  await refresh.press("Enter");
  await expect(alice.getByText("No reviewer assigned")).toBeVisible();
  await label.fill("alice");
  await label.press("Enter");
  await expect(alice.getByRole("alert")).toContainText(
    "Assignment unavailable",
  );
  await expect(refresh).toBeEnabled();
  await refresh.press("Enter");
  await expect(alice.getByText("No reviewer assigned")).toBeVisible();
  await label.fill("bob");
  await label.press("Enter");
  await expect(alice.getByText("Assigned to bob")).toBeVisible();
  await expect(alice.getByText("Human review · Cleared")).toBeVisible();
} finally {
  await browser.close();
}
