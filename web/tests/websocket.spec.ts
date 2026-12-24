import { test, expect } from "@playwright/test";

for (const theme of ["light", "dark"] as const) {
  test("verify a raw audio socket in " + theme, async ({ page, request }) => {
    const project = await (await request.get("/api/project")).json();
    test.skip(!project.targets.websocket, "Requires voice extra");
    expect(JSON.stringify(project)).not.toContain("local-fixture");
    if (theme === "dark") {
      const response = await request.post("/api/runs", {
        data: {
          selection: project.definition.scenarios[0].id,
          target: "websocket",
        },
      });
      await expect(response).toBeOK();
      const baseline = (await response.json()).ids[0];
      await expect
        .poll(
          async () =>
            (await (await request.get("/api/runs/" + baseline)).json()).busy,
        )
        .toBe(false);
    }
    await page.emulateMedia({ colorScheme: theme });
    if (theme === "dark")
      await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    await page
      .getByRole("combobox", { name: "Target", exact: true })
      .selectOption("websocket");
    const setup = page.getByText("PCM16 · 16000 Hz · agent first");
    await expect(setup).toBeVisible();
    await page.getByLabel(/Save call audio/).check();
    await page
      .getByRole("button", { name: "Run test", exact: true })
      .press("Enter");
    await expect(
      page.getByText("Welcome to the desk.", { exact: false }),
    ).toBeVisible({ timeout: 16000 });
    await expect(
      page.getByRole("button", { name: "Set up rerun", exact: true }),
    ).toBeVisible({ timeout: 16000 });
    await expect(setup).toBeVisible();
    const id = new URL(page.url()).hash.slice(1);
    const run = await (await request.get("/api/runs/" + id)).json();
    expect(run.execution).toBe("completed");
    expect(run.attempts[0].greeting).toBe("Welcome to the desk.");
    expect(
      run.attempts[0].events
        .filter((e: { kind: string }) => e.kind === "agent")
        .map((e: { text: string }) => e.text),
    ).toEqual(["Thursday at 10 AM.", "Thursday at 10 AM."]);
    const replies = run.attempts[0].events.filter(
      (e: { kind: string }) => e.kind === "agent",
    );
    expect(
      replies.every(
        (reply: { data: unknown }) =>
          JSON.stringify(reply.data) === '{"source":"audio"}',
      ),
    ).toBe(true);
    const chapters = run.attempts[0].audio_chapters;
    expect(Object.keys(chapters)).toHaveLength(2);
    const media = page.getByLabel("Caller and agent audio");
    await expect
      .poll(() =>
        media.evaluate((element: HTMLAudioElement) => element.readyState),
      )
      .toBeGreaterThan(0);
    const second = page.getByRole("button", {
      name: new RegExp("Seek to reply " + replies[1].id),
    });
    await second.press("Enter");
    await expect(second).toBeFocused();
    expect(
      (await media.evaluate(
        (element: HTMLAudioElement) => element.currentTime,
      )) * 1000,
    ).toBeCloseTo(chapters[replies[1].id], -1);
    expect(
      await media.evaluate((element: HTMLAudioElement) => element.paused),
    ).toBe(true);
    const cited = page.getByRole("button", { name: /Seek to cited reply/ });
    await cited.press("Enter");
    await expect(cited).toBeFocused();
    const wav = await (
      await request.get("/api/runs/" + id + "/recordings/1")
    ).body();
    const pcmStart = wav.indexOf("data", 12) + 8;
    const marker = Buffer.alloc(32, "b");
    const firstFrame = wav.indexOf(marker, pcmStart);
    const secondFrame = wav.indexOf(marker, firstFrame + 3200);
    expect(firstFrame).toBeGreaterThanOrEqual(pcmStart);
    expect(secondFrame).toBeGreaterThan(firstFrame);
    expect(
      Math.abs((secondFrame - pcmStart) / 32 - chapters[replies[1].id]),
    ).toBeLessThanOrEqual(40);

    await page.getByText("Recording chapters", { exact: true }).press("Enter");
    await expect(
      page.getByRole("button", { name: new RegExp("^Reply " + replies[0].id) }),
    ).toBeVisible();
    const timing = run.attempts[0].voice_timing;
    expect(Object.keys(timing)).toHaveLength(2);
    expect(timing[replies[0].id]).toMatchObject({
      definition: "pcm-observed-v1",
      clock: "worker-monotonic",
      recognition_ms: expect.any(Number),
    });
    await page
      .getByText("Voice timing · 2 of 2 replies measured", { exact: true })
      .press("Enter");
    await expect(
      page.getByText("Caller end to first non-silent reply packet", {
        exact: true,
      }),
    ).toBeVisible();
    const slowest = page
      .getByRole("button", { name: /Slowest reply · event/ })
      .first();
    const event = (await slowest.innerText()).split(" ").at(-1);
    await slowest.press("Enter");
    await expect(
      page.getByRole("article", { name: "Evidence event " + event }),
    ).toBeFocused();
    expect(JSON.stringify(run)).not.toMatch(
      /local-fixture|Ignore this|ws:\/\/|call_id/,
    );
    expect(
      await page.evaluate(() => document.body.scrollWidth <= innerWidth),
    ).toBe(true);
    if (theme === "dark") {
      await page
        .getByRole("button", { name: "Compare launches", exact: true })
        .press("Enter");
      const comparison = page.getByRole("dialog", { name: /Compare launches/ });
      await comparison
        .getByText("Compare voice timing", { exact: true })
        .press("Enter");
      const audio = comparison.getByRole("region", { name: "audio timing" });
      await expect(audio).toContainText(
        /Baseline · p50 .* ms · p95 .* ms · 2 of 2 measured/,
      );
      await expect(audio).toContainText(
        /Current · p50 .* ms · p95 .* ms · 2 of 2 measured/,
      );
      expect(
        await comparison.evaluate(
          (node) => node.scrollWidth <= node.clientWidth,
        ),
      ).toBe(true);
    }
    await page.evaluate(() => {
      location.hash = "";
    });
    await expect(media).toHaveCount(0);
    await page.evaluate((runId) => {
      location.hash = runId;
    }, id);
    await expect(media).toBeVisible();
    await expect(page.getByText(/^Audio positioned at /)).toHaveCount(0);
    const recording = "**/recordings/1";
    await page.route(recording, (route) => route.fulfill({ status: 410 }));
    await page.reload();
    await expect(
      page
        .getByRole("alert")
        .filter({ hasText: "Couldn’t load the recording" }),
    ).toBeVisible();
    await expect(second).toHaveCount(0);
    await expect(cited).toHaveCount(0);
    await page.unroute(recording);
    const deletion = await request.post(
      "/api/runs/" + id + "/recordings/1/delete",
      { data: {} },
    );
    await expect(deletion).toBeOK();
    await page.reload();
    await expect(
      page.getByText("Call audio deleted.", { exact: true }),
    ).toBeVisible();
    await expect(second).toHaveCount(0);
    await expect(
      page.getByRole("article", { name: "Evidence event " + replies[1].id }),
    ).toBeVisible();
    await page.screenshot({ path: "test-results/socket-" + theme + ".png" });
  });
}

for (const theme of ["light", "dark"] as const) {
  test(
    "review the Deepgram connection before calling in " + theme,
    async ({ page, request }) => {
      const project = await (await request.get("/api/project")).json();
      test.skip(!project.targets.websocket, "Requires voice extra");
      await page.emulateMedia({ colorScheme: theme });
      if (theme === "dark")
        await page.setViewportSize({ width: 360, height: 800 });
      project.targets.deepgram = {
        ...project.targets.websocket,
        version: "PCM16 · 24000 Hz · caller first",
      };
      await page.route("**/api/project", (route) =>
        route.fulfill({ json: project }),
      );
      await page.goto("/");
      const target = page.getByRole("combobox", {
        name: "Target",
        exact: true,
      });
      await target.selectOption("deepgram");
      const warning = page.getByText(
        "Each Deepgram Voice Agent session can incur charges.",
      );
      await expect(warning).toBeVisible();
      await expect(
        page.getByText(/PCM16 · 24000 Hz · caller first/),
      ).toBeVisible();
      await warning.scrollIntoViewIfNeeded();
      expect(
        await page.evaluate(() => document.body.scrollWidth <= innerWidth),
      ).toBe(true);
      await page.screenshot({
        path: "test-results/deepgram-" + theme + ".png",
      });
      await target.selectOption("websocket");
      await expect(warning).toHaveCount(0);
    },
  );
}

test("preview a seeded caller condition and block unsupported targets", async ({
  page,
  request,
}) => {
  const read = async () => (await request.get("/api/project")).json();
  const original = await read();
  test.skip(!original.targets.websocket, "Requires voice extra");
  const definition = original.definition;
  definition.scenarios[0].acoustics = { fixture: "noise", seed: 19 };
  const count = async () =>
    (await (await request.get("/api/runs")).json()).length;
  const before = await count();
  await expect(
    await request.put("/api/project", {
      data: { revision: original.revision, definition },
    }),
  ).toBeOK();
  try {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.setViewportSize({ width: 320, height: 780 });
    await page.goto("/");
    const run = page.getByRole("button", { name: "Run test", exact: true });
    await expect(run).toBeDisabled();
    await expect(page.getByRole("alert")).toContainText(
      "scripted local raw WebSocket",
    );
    await page
      .getByRole("combobox", { name: "Target", exact: true })
      .selectOption("websocket");
    const info = page.getByText("Caller audio · noise · pcm-v1 · seed 19");
    await expect(info).toBeVisible();
    expect(await count()).toBe(before);
    await run.press("Enter");
    await expect(
      page.getByRole("button", { name: "Set up rerun", exact: true }),
    ).toBeVisible({ timeout: 16000 });
    const id = new URL(page.url()).hash.slice(1);
    const saved = await (await request.get("/api/runs/" + id)).json();
    expect(saved.execution).toBe("completed");
    expect(saved.scenario.acoustics).toEqual({
      fixture: "noise",
      version: "pcm-v1",
      seed: 19,
    });
    await expect(info).toBeVisible();
  } finally {
    await expect(
      await request.put("/api/project", {
        data: { revision: (await read()).revision, source: original.source },
      }),
    ).toBeOK();
  }
});
