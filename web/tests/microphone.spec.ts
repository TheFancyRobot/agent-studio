import {
  test,
  expect,
  type Page,
  type APIRequestContext,
} from "@playwright/test";
import { openSections } from "./sections";

test.use({
  launchOptions: {
    args: [
      "--use-fake-device-for-media-stream",
      "--use-fake-ui-for-media-stream",
    ],
  },
});

test("preview, discard and send a microphone turn through Pipecat", async ({
  page,
  request,
}) => {
  const { targets } = await (await request.get("/api/project")).json();
  test.skip(
    !process.env.CI && !targets["pipecat-audio"],
    "Install Pipecat with uv sync --locked --extra voice",
  );
  expect(targets["pipecat-audio"]).toBeDefined();
  test.setTimeout(60000);
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.addInitScript(() => {
    const devices = navigator.mediaDevices;
    const capture = devices.getUserMedia.bind(devices);
    devices.getUserMedia = async (constraints) => {
      const stream = await capture(constraints);
      Object.assign(window, { stream });
      return stream;
    };
  });
  const active = () =>
    page.evaluate(
      () => (window as Window & { stream?: MediaStream }).stream?.active,
    );
  let sends = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/audio-turn")) sends++;
  });
  await page.goto("/");
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption("pipecat-audio");
  await button("Interactive").click();
  await button("Start session").click();
  await expect(button("Record")).toBeVisible({ timeout: 20000 });
  expect(await active()).toBeUndefined();
  await page.getByLabel("Follow", { exact: true }).check();
  await button("Record").press("Enter");
  await expect(page.getByRole("timer")).toContainText("1 / 30 s");
  await expect(button("Stop")).toBeFocused();
  await request.post("/api/runs", { data: { selection: "confirm" } });
  await expect(button("Resume Follow")).toBeDisabled();
  await expect(button("Stop")).toBeFocused();
  await page.screenshot({ path: "test-results/microphone.png" });
  await button("Stop").press("Space");
  const preview = page.getByRole("button", { name: /^Preview ·/ });
  await expect(preview).toBeVisible();
  expect(await active()).toBe(false);
  await expect(preview).toBeFocused();
  await preview.press("Enter");
  await expect(
    page.getByRole("button", { name: /Stop preview/ }),
  ).toBeVisible();
  await button("Discard").click();
  await expect(button("Record")).toBeFocused();
  expect(sends).toBe(0);
  await expect(button("Resume Follow")).toBeEnabled();

  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await button("Record").click();
  await expect(page.getByRole("timer")).toContainText("1 / 30 s");
  await button("Mute").press("Space");
  await expect(page.getByRole("timer")).toContainText("Muted · 3 / 30 s");
  await page.screenshot({ path: "test-results/muted.png", fullPage: true });
  await button("Unmute").press("Enter");
  await expect(page.getByRole("timer")).toContainText("Recording · 5 / 30 s");
  await button("Stop").click();
  await expect(preview).toBeVisible();
  await expect(page.getByText(/Call recording off/)).toBeVisible();
  await page.screenshot({ path: "test-results/preview.png", fullPage: true });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  const upload = page.waitForRequest((r) => r.url().endsWith("/audio-turn"));
  await button("Send audio").click();
  const pcm = Buffer.from((await upload).postDataJSON().pcm, "base64");
  expect(pcm.subarray(0, 32000).some(Boolean)).toBe(true);
  expect(pcm.subarray(64000, 88000).every((v) => v === 0)).toBe(true);
  expect(pcm.subarray(128000).some(Boolean)).toBe(true);
  await expect(page.getByText(/Voice input ·/)).toBeVisible();
  await expect(page.getByText("Received microphone audio.")).toBeVisible({
    timeout: 10000,
  });
  expect(sends).toBe(1);
  await button("Record").click();
  await expect(button("Stop")).toBeVisible();
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));
    Reflect.deleteProperty(document, "hidden");
  });
  await expect.poll(active).toBe(false);
  await button("Record").click();
  await expect(button("Stop")).toBeVisible();
  await page.goBack();
  await expect.poll(active).toBe(false);
  await page.goForward();
  await expect(button("Record")).toBeVisible();

  await button("Record").click();
  await expect(button("Stop")).toBeVisible();
  await button("Cancel run").click();
  await expect(page.getByRole("dialog")).toContainText("Unsent audio");
  await button("Keep running").click();
  expect(await active()).toBe(true);
  const release = Promise.withResolvers<void>();
  await page.route(
    "**/cancel",
    async (r) => {
      await release.promise;
      await r.fulfill({
        status: 422,
        json: { detail: "Synthetic cancellation failure" },
      });
    },
    { times: 1 },
  );
  try {
    await button("Cancel run").click();
    await button("Confirm cancellation").click();
    await expect.poll(active).toBe(false);
  } finally {
    release.resolve();
  }
  await expect(button("Record")).toBeEnabled();

  await page.evaluate(() => {
    const capture = navigator.mediaDevices.getUserMedia;
    navigator.mediaDevices.getUserMedia = async (constraints) => {
      const stream = await capture(constraints);
      await new Promise((resolve) =>
        window.addEventListener("grant", resolve, { once: true }),
      );
      return stream;
    };
  });
  await button("Record").click();
  await expect.poll(active).toBe(true);
  await button("Discard").click();
  await page.evaluate(() => window.dispatchEvent(new Event("grant")));
  await expect.poll(active).toBe(false);
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException("denied", "NotAllowedError");
    };
  });
  await button("Record").click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Check microphone access" }),
  ).toBeVisible();
  await expect(page.getByLabel("Caller message")).toBeEditable();
  await button("End and evaluate").click();
  await expect(button("Set up rerun")).toBeVisible({ timeout: 10000 });
  expect(sends).toBe(1);
});

test("the recording prompt identifies the original provider account", async ({
  page,
  request,
}) => {
  const { ids } = await (
    await request.post("/api/runs", { data: { selection: "confirm" } })
  ).json();
  const path = "/api/runs/" + ids[0];
  await expect
    .poll(async () => (await (await request.get(path)).json()).busy)
    .toBe(false);
  const run = await (await request.get(path)).json();
  await page.route("**" + path + "/events", (route) => route.abort());
  await page.route("**" + path, (route) =>
    route.fulfill({
      json: {
        ...run,
        busy: true,
        execution: "waiting",
        audio_turn: 2,
        target: "vapi-voice.qa.1234567890",
        target_label: "Booking desk",
        target_account: "vapi.qa",
        mode: "audio",
      },
    }),
  );
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto("/#" + ids[0]);
  await page.getByRole("button", { name: "Record", exact: true }).click();
  await expect(
    page.getByText(
      /Voice to vapi\.qa · Booking desk · Assistant · Voice · 34567890/,
    ),
  ).toBeVisible();
});

test("the audio processor stops at 30 seconds even without a Stop click", async ({
  page,
}) => {
  await page.goto("/");
  const frames = await page.evaluate(async () => {
    const audio = new OfflineAudioContext(1, 31 * 16000, 16000);
    await audio.audioWorklet.addModule("/microphone.js");
    const source = audio.createConstantSource();
    const recorder = new AudioWorkletNode(audio, "microphone");
    const size = new Promise<number>((resolve) => {
      recorder.port.onmessage = ({ data }) => {
        if (data instanceof Float32Array) resolve(data.length);
      };
    });
    source.connect(recorder).connect(audio.destination);
    source.start();
    await audio.startRendering();
    return size;
  });
  expect(frames).toBe(480000);
});

test("schedule an interruption and inspect the target report", async ({
  page,
  request,
}) => {
  const project = await (await request.get("/api/project")).json();
  test.skip(
    !process.env.CI && !project.targets["pipecat-audio"],
    "Install the voice extra",
  );
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  try {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await button("Edit").click();
    await page.getByLabel("Default target").selectOption("pipecat-audio");
    await page.getByLabel("Turn 1", { exact: true }).fill("First question");
    await button("Add turn").click();
    await page.getByLabel("Turn 3", { exact: true }).fill("Correction");
    await page.getByLabel("Interrupt the agent").press("Space");
    const interrupt = page.getByLabel("Interrupting turn");
    await expect(interrupt).toHaveValue("2");
    await interrupt.selectOption("3");
    await expect(page.getByLabel("Delay (ms)")).toHaveAccessibleDescription(
      /Agent says.*Target reports interruption.*inconclusive/i,
    );
    await page.getByLabel("Delay (ms)").fill("-1");
    await button("Save changes").click();
    await expect(page.getByText(/whole number from 0/)).toBeVisible();
    await page.getByLabel("Delay (ms)").fill("180");
    await page.screenshot({ path: "test-results/timing.png" });
    await button("Add check").click();
    await page.getByLabel("Check name").last().fill("Verify interruption");
    await page
      .getByRole("combobox", { name: "Rule", exact: true })
      .last()
      .selectOption("interruption");
    const scopes = page.getByRole("spinbutton", { name: "Turn", exact: true });
    await scopes.last().fill("3");
    await button("Remove turn 2").click();
    const removal = page.getByRole("dialog", { name: "Remove turn 2?" });
    await expect(removal).toContainText("Interruption · Turn 3 → 2");
    await removal.getByLabel("Confirm the requested day").selectOption("2");
    await button("Apply removal").click();
    await expect(interrupt).toHaveValue("2");
    await openSections(page);
    await expect(scopes.last()).toHaveValue("2");
    await expect(scopes.nth(0)).toHaveValue("1");
    await expect(scopes.nth(1)).toHaveValue("");
    await expect(scopes.nth(2)).toHaveValue("2");
    await button("Save changes").click();
    await expect(page.getByText(/Interrupt 180 ms/)).toBeVisible();
    await button("Run test").click();
    await expect(button("Set up rerun")).toBeVisible({ timeout: 20000 });
    await expect(page.getByText("Heard the correction.")).toBeVisible();
    await expect(page.getByText("Stale reply")).toHaveCount(0);
    const rule = page.getByRole("button", { name: /Verify interruption/ });
    await expect(rule).toContainText(/pass/i);
    await rule.click();
    await expect(page.locator("article .match")).toHaveCount(2);
    await page.screenshot({
      path: "test-results/interrupt.png",
      fullPage: true,
    });
  } finally {
    const { revision } = await (await request.get("/api/project")).json();
    expect(
      (
        await request.put("/api/project", {
          data: { revision, source: project.source },
        })
      ).ok(),
    ).toBe(true);
  }
});

async function sendQuestion(
  page: Page,
  request: APIRequestContext,
  question: string,
) {
  const { targets } = await (await request.get("/api/project")).json();
  test.skip(
    !process.env.CI && !targets["pipecat-audio"],
    "Install the voice extra",
  );
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  await page.goto("/");
  await page
    .getByRole("combobox", { name: "Target", exact: true })
    .selectOption("pipecat-audio");
  await button("Interactive").click();
  await button("Start session").click();
  const input = page.getByLabel("Caller message");
  await expect(input).toBeVisible({ timeout: 20000 });
  await input.fill(question);
  await button("Send").press("Enter");
  const path = "/api/runs/" + new URL(page.url()).hash.slice(1);
  return { button, input, path };
}

test("partial recognition updates one row until the target sends evidence", async ({
  page,
  request,
}) => {
  // Hold the post-send refresh and polling so only the stream can deliver the final.
  const delayed = Promise.withResolvers<object>();
  let hold = false;
  page.on("request", (r) => {
    if (r.url().endsWith("/turn")) hold = !!r.postDataJSON().text;
  });
  await page.route("**/api/runs/*", async (route) => {
    if (!hold) return route.continue();
    await route.fulfill({ json: await delayed.promise });
  });
  const { button, input, path } = await sendQuestion(
    page,
    request,
    "Check recognition",
  );
  const partial = page.getByRole("article").filter({ hasText: "Interim" });
  await expect(partial).toContainText("Fry");
  const interim = await (await request.get(path)).json();
  expect(interim.partial_recognition.text).toBe("Fry");
  await expect(partial).not.toHaveAttribute("id");
  await partial.screenshot({ path: "test-results/interim.png" });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(partial).toContainText("Fried egg");
  await expect(page.getByText("Fry", { exact: true })).toHaveCount(0);
  await partial.screenshot({ path: "test-results/interim-dark.png" });
  await expect(page.getByText("Friday", { exact: true })).toBeVisible();
  await expect(partial).toHaveCount(0);
  hold = false;
  delayed.resolve(interim);
  await expect(
    page.getByRole("button", { name: /^Record( reply)?$/ }),
  ).toBeEnabled();
  expect(await partial.count()).toBe(0);
  await expect(page.getByText("Friday", { exact: true })).toBeVisible();
  await expect(input).toHaveValue("");
  const run = await (await request.get(path)).json();
  expect(run.partial_recognition).toBeUndefined();
  expect(run.attempts[0].events[1]).toMatchObject({
    id: 2,
    kind: "recognition",
    text: "Friday",
  });
  await button("End and evaluate").click();
  await expect(button("Set up rerun")).toBeVisible({ timeout: 10000 });
});

async function speakingAgent(
  page: Page,
  request: APIRequestContext,
  question: string,
) {
  const { button, input, path } = await sendQuestion(page, request, question);
  await expect(page.getByText(/Agent speaking ·/)).toBeVisible();
  const { live } = await (await request.get(path)).json();
  return { button, input, path, live };
}

test("interrupt a speaking agent with an explicit microphone send", async ({
  page,
  request,
}) => {
  const { button, input, path, live } = await speakingAgent(
    page,
    request,
    "First question",
  );
  expect(live.turn).toBe(2);
  expect(live.window).toMatch(/^[0-9a-f]{32}$/);
  const submit = (data: object) => request.post(path + "/audio-turn", { data });
  for (const invalid of [
    { turn: 2, pcm: "YWI=" },
    { ...live, turn: 1, pcm: "YWI=" },
    { ...live, window: "0".repeat(32), pcm: "YWI=" },
    { ...live, pcm: "bad!" },
  ]) {
    const res = await submit(invalid);
    expect(res.status()).toBe(422);
  }
  await button("Record reply").press("Enter");
  await expect(page.getByRole("timer")).toContainText("1 / 30 s");
  await expect(button("Stop")).toBeFocused();
  await page.screenshot({ path: "test-results/live.png" });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await button("Interrupt now").focus();
  await page.screenshot({
    path: "test-results/live-narrow.png",
    fullPage: true,
  });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  const upload = page.waitForRequest((r) => r.url().endsWith("/audio-turn"));
  await page.keyboard.press("Space");
  const payload = (await upload).postDataJSON();
  expect(payload).toMatchObject(live);
  await expect(page.getByText("Heard the correction.")).toBeVisible({
    timeout: 10000,
  });
  await expect(
    page.getByText("Target reported an interruption."),
  ).toBeVisible();
  await expect(input).toBeVisible();
  const run = await (await request.get(path)).json();
  expect(run.audio_turn).toBe(3);
  expect(run.live).toBeUndefined();
  expect(JSON.stringify(run)).not.toContain(payload.pcm);
  expect(JSON.stringify(run)).not.toContain(live.window);
  const events = run.attempts[0].events;
  expect(
    events.map((e: { kind: string; turn: number }) => [e.kind, e.turn]),
  ).toEqual([
    ["caller", 1],
    ["caller", 2],
    ["interruption", 2],
    ["interruption", 2],
    ["agent", 2],
  ]);
  expect(events[1].data.duration_ms).toBeGreaterThanOrEqual(1000);
  expect(events[2].data.elapsed_ms).toBeGreaterThanOrEqual(1000);
  expect((await submit(payload)).status()).toBe(422);
  await button("End and evaluate").click();
  await expect(button("Set up rerun")).toBeVisible({ timeout: 10000 });
});

test("a missed live interruption requires a separate send", async ({
  page,
  request,
}) => {
  const { button, path, live } = await speakingAgent(
    page,
    request,
    "Short answer",
  );
  let uploads = 0;
  page.on("request", (req) => {
    if (req.url().endsWith("/audio-turn")) uploads++;
  });
  await button("Record reply").click();
  await expect(button("Interrupt now")).toBeEnabled();
  await expect(page.getByText(/Agent finished ·/)).toBeVisible({
    timeout: 10000,
  });
  await button("Stop").click();
  await expect(button("Interrupt now")).toBeDisabled();
  await expect(button("Send as next turn")).toBeEnabled();
  expect(uploads).toBe(0);
  for (const window of [live.window, null]) {
    const response = await request.post(path + "/audio-turn", {
      data: { turn: 2, window, pcm: "YWI=" },
    });
    expect(response.status()).toBe(422);
  }
  await button("Send as next turn").click();
  await expect(page.getByText("Received microphone audio.")).toBeVisible({
    timeout: 10000,
  });
  expect(uploads).toBe(1);
  await button("End and evaluate").click();
  await expect(button("Set up rerun")).toBeVisible({ timeout: 10000 });
});

test("another client interrupting keeps the browser's unsent reply", async ({
  page,
  request,
}) => {
  const { button, path, live } = await speakingAgent(
    page,
    request,
    "First question",
  );
  await button("Record reply").click();
  await expect(page.getByRole("timer")).toContainText("1 / 30 s");
  await button("Stop").click();
  const preview = page.getByRole("button", { name: /^Preview ·/ });
  await expect(preview).toBeVisible();
  const duration = await preview.innerText();
  const other = await request.post(path + "/audio-turn", {
    data: { ...live, pcm: btoa("cd".repeat(3200)) },
  });
  expect(other.ok()).toBe(true);
  await expect(page.getByText("Heard the correction.")).toBeVisible();
  await expect(preview).toHaveText(duration);
  await expect(button("Interrupt now")).toBeDisabled();
  await expect(button("Send as next turn")).toBeEnabled({ timeout: 10000 });
  await expect(preview).toHaveText(duration);
  await button("Discard").click();
  await expect(button("Record")).toBeVisible();
  await button("End and evaluate").click();
  await expect(button("Set up rerun")).toBeVisible({ timeout: 10000 });
});
