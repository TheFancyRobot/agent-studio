import { test, expect } from "@playwright/test";

test("workspace drawer traps focus, restores the trigger and follows the layout breakpoint", async ({
  page,
}) => {
  const resize = (width: number) =>
    page.setViewportSize({ width, height: 740 });
  const toggle = page.getByRole("button", { name: "Toggle navigation" });
  const nav = page.getByRole("navigation", { name: "Workspace" });
  const drawer = page.getByRole("dialog", { name: "Workspace navigation" });
  await resize(780);
  await page.goto("/");
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(nav).toBeHidden();
  await toggle.press("Enter");
  await expect(
    page.locator('[aria-label="Toggle navigation"]'),
  ).toHaveAttribute("aria-expanded", "true");
  const close = drawer.getByRole("button", { name: "Close" });
  await expect(close).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(nav.getByLabel("Search workspace")).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(close).toBeFocused();
  // The main pane must also be inert to programmatic focus while covered.
  await page.locator("main button:enabled").first().focus();
  await expect(close).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(toggle).toBeFocused();
  await expect(nav).toBeHidden();
  await resize(779);
  await toggle.click();
  await nav
    .getByRole("button", { name: "Confirm an existing booking", exact: true })
    .press("Enter");
  await expect(
    page.getByRole("heading", { name: "Confirm an existing booking" }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await toggle.click();
  await resize(781);
  await expect(drawer).toHaveCount(0);
  await expect(toggle).toBeHidden();
  await expect(nav).toBeVisible();
  await resize(780);
  await expect(nav).toBeHidden();
  await resize(375);
  await toggle.click();
  await close.press("Enter");
  await expect(toggle).toBeFocused();
});

for (const delay of ["send", "refresh", "rejection", "untouched rejection"]) {
  test(
    delay === "untouched rejection"
      ? "restore a rejected caller message when the composer is untouched"
      : "keep a newer caller draft during delayed " + delay,
    async ({ page, request }) => {
      const { ids } = await (
        await request.post("/api/runs", {
          data: { selection: "reschedule", manual: true },
        })
      ).json();
      const path = "/api/runs/" + ids[0];
      const message = page.getByLabel("Caller message");
      const send = page.getByRole("button", { name: "Send", exact: true });
      await page.goto("/#" + ids[0]);
      const first = "Please move my appointment";
      await message.fill(first);
      const release = Promise.withResolvers<void>();
      const intercepted = Promise.withResolvers<void>();
      const rejected = delay.endsWith("rejection");
      await page.route(
        "**" + path + "/turn",
        async (route) => {
          if (rejected) {
            intercepted.resolve();
            await release.promise;
            return route.fulfill({
              status: 422,
              json: { detail: "Send rejected" },
            });
          }
          const response = await route.fetch();
          if (delay === "refresh") {
            await page.route(
              "**" + path,
              async (read) => {
                intercepted.resolve();
                await release.promise;
                await read.continue();
              },
              { times: 1 },
            );
          } else {
            intercepted.resolve();
            await release.promise;
          }
          await route.fulfill({ response });
        },
        { times: 1 },
      );
      const untouched = delay === "untouched rejection";
      const next = delay === "send" || untouched ? first : "Friday morning";
      try {
        await message.press("Enter");
        await intercepted.promise;
        if (!rejected) await expect(page.getByText(/Of course/)).toBeVisible();
        if (untouched) await expect(message).toHaveValue("");
        else await message.pressSequentially(next);
        await expect(send).toBeDisabled();
        release.resolve();
        if (rejected)
          await expect(page.getByRole("alert")).toContainText("Send rejected");
        await expect(send).toBeEnabled();
        await expect(message).toHaveValue(next);
        const sent = page.waitForResponse("**" + path + "/turn");
        await send.click();
        const response = await sent;
        expect(response.ok()).toBe(true);
        expect(response.request().postDataJSON()).toEqual({ text: next });
        await expect(message).toHaveValue("");
      } finally {
        release.resolve();
        await expect(
          await request.post(path + "/cancel", { data: {} }),
        ).toBeOK();
        await expect
          .poll(async () => (await (await request.get(path)).json()).busy)
          .toBe(false);
      }
    },
  );
}

test("navigate a full library and return from a cited event after 50 caller turns", async ({
  page,
  request,
}) => {
  test.setTimeout(60000);
  const read = async () => (await request.get("/api/project")).json();
  const original = await read();
  const definition = original.definition;
  definition.scenarios = Array.from({ length: 100 }, (_, i) => ({
    id: "case-" + (i + 1),
    name: "Booking case " + (i + 1),
    target: "demo",
    turns:
      i === 99
        ? Array.from({ length: 50 }, (_, j) =>
            j === 0
              ? "When?\n" + "x".repeat(7800)
              : "When is my next appointment?",
          )
        : ["When?"],
    checks: [
      { name: "Final reply", kind: "contains", expect: "Thursday", turn: 50 },
    ],
  }));
  definition.suites = {};
  const saved = await request.put("/api/project", {
    data: { revision: original.revision, definition },
  });
  expect(saved.ok()).toBeTruthy();
  try {
    await page.goto("/");
    const nav = page.getByRole("navigation");
    await expect(nav.getByRole("button", { name: /Booking case/ })).toHaveCount(
      100,
    );
    await page.getByLabel("Search workspace").fill("case-100");
    await expect(nav.getByRole("button", { name: /Booking case/ })).toHaveCount(
      1,
    );
    await nav.getByRole("button", { name: "Booking case 100" }).press("Enter");
    await page
      .getByRole("button", { name: "Run test", exact: true })
      .press("Enter");
    const check = page.getByRole("button", {
      name: /Final reply.*Evidence #100/,
    });
    await expect(check).toBeVisible({ timeout: 42000 });
    await expect(page.getByRole("article")).toHaveCount(100);
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme });
      if (colorScheme === "dark")
        await page.setViewportSize({ width: 360, height: 740 });
      await check.press("Enter");
      const event = page.getByRole("article", {
        name: "Evidence event 100",
        exact: true,
      });
      await expect(event).toBeFocused();
      await expect(event).toBeInViewport();
      await expect(event).toContainText("Thursday");
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      await page.keyboard.press("Tab");
      await expect(
        event.getByRole("button", { name: "Back to check" }),
      ).toBeFocused();
      await event.screenshot({
        path: "test-results/jump-" + colorScheme + ".png",
      });
      await page.keyboard.press("Enter");
      await expect(check).toBeFocused();
      await expect(check).toBeInViewport();
    }
  } finally {
    expect(
      (
        await request.put("/api/project", {
          data: { revision: (await read()).revision, source: original.source },
        })
      ).ok(),
    ).toBe(true);
  }
});

test("retry read failures without repeating a launch or clearing action errors", async ({
  page,
}) => {
  let offline = true,
    launches = 0;
  await page.route("**/api/project", (route) =>
    offline ? route.abort() : route.continue(),
  );
  await page.route("**/api/runs", (route) => {
    if (route.request().method() === "POST") {
      launches++;
      return route.fulfill({
        status: 422,
        json: { detail: "Project changed before launch" },
      });
    }
    return route.continue();
  });
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText(
    "Could not open workspace",
  );
  offline = false;
  const launch = page.getByRole("button", { name: "Run test", exact: true });
  await expect(launch).toBeVisible({ timeout: 8000 });
  await launch.press("Enter");
  const failure = page
    .getByRole("alert")
    .filter({ hasText: "Project changed before launch" });
  await expect(failure).toBeVisible();
  offline = true;
  const retry = page.getByRole("status").filter({ hasText: "Refresh failed" });
  await expect(retry).toContainText("Can’t reach Studio");
  await expect(failure).toBeVisible();
  const header = page.locator("header");
  await expect(header).toContainText("Disconnected");
  offline = false;
  await expect(retry).toHaveCount(0, { timeout: 8000 });
  await expect(header).toContainText("Local workspace");
  await expect(failure).toBeVisible();
  expect(launches).toBe(1);
});

test("name the page, explain a server error and load without blocked content", async ({
  page,
}) => {
  const blocked: string[] = [];
  page.on("console", (message) => {
    if (message.text().includes("Content Security Policy"))
      blocked.push(message.text());
  });
  await page.goto("/");
  await expect(page).toHaveTitle(
    "Reschedule an appointment · workspace · Agent Studio",
  );
  await page.route("**/api/project/preview", (route) =>
    route.fulfill({
      status: 500,
      contentType: "text/plain",
      body: "Internal Server Error",
    }),
  );
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("Changed");
  await dialog.getByRole("button", { name: "Preview", exact: true }).click();
  const feedback = dialog.getByRole("heading", {
    name: /Studio couldn’t complete/,
  });
  await expect(feedback).toBeFocused();
  await expect(feedback).toHaveText(
    "Studio couldn’t complete this request (500). Check the current state before trying again.",
  );
  expect(blocked).toEqual([]);
  await page.goto("/#" + "0".repeat(32));
  await page.reload();
  await expect(
    page.getByRole("heading", { level: 1, name: "Run unavailable" }),
  ).toBeVisible();
  await expect(page).toHaveTitle("Agent Studio");
});

test("a link followed during the first paint opens its run", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", {
      data: { selection: "reschedule", target: "demo", manual: false },
    })
  ).json();
  await expect
    .poll(
      async () =>
        (await (await request.get("/api/runs/" + ids[0])).json()).busy,
    )
    .toBe(false);
  await page.addInitScript((id) => {
    if (location.hash) return;
    new MutationObserver((_, o) => {
      if (!document.getElementById("root")?.hasChildNodes()) return;
      o.disconnect();
      location.hash = id;
    }).observe(document, { childList: true, subtree: true });
  }, ids[0]);
  await page.goto("/");
  await expect(page.getByText("Run history", { exact: true })).toBeVisible();
});

test("a run that opens after a failed request receives focus", async ({
  page,
  request,
}) => {
  const ids: string[] = [];
  for (let i = 0; i < 2; i++) {
    const launched = await request.post("/api/runs", {
      data: { selection: "reschedule", target: "demo", manual: false },
    });
    ids.push((await launched.json()).ids[0]);
    await expect
      .poll(
        async () =>
          (await (await request.get("/api/runs/" + ids[i])).json()).busy,
      )
      .toBe(false);
  }
  await page.goto("/#" + ids[1]);
  let offline = true;
  await page.route("**/api/runs/" + ids[0], (route) =>
    offline ? route.abort() : route.continue(),
  );
  await page.getByRole("button", { name: "Run history", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button")
    .filter({ hasText: ids[0].slice(0, 8) })
    .first()
    .press("Enter");
  await expect(
    page.getByRole("heading", { level: 1, name: "Run unavailable" }),
  ).toBeFocused();
  offline = false;
  await expect(
    page.getByRole("heading", { level: 1, name: "Reschedule an appointment" }),
  ).toBeFocused({ timeout: 8000 });
});
