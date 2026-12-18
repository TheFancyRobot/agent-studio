import { test, expect } from "@playwright/test";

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
}) => {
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
  await button("Record").press("Enter");
  await expect(page.getByRole("timer")).toContainText("1 / 30 s");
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

  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 844 });
  await button("Record").click();
  await expect(page.getByRole("timer")).toContainText("1 / 30 s");
  await button("Stop").click();
  await expect(preview).toBeVisible();
  await expect(page.getByText(/Call recording off/)).toBeVisible();
  await page.screenshot({ path: "test-results/preview.png", fullPage: true });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await button("Send audio").click();
  await expect(page.getByText(/Voice input ·/)).toBeVisible();
  await expect(page.getByText("Received microphone audio.")).toBeVisible({
    timeout: 10000,
  });
  expect(sends).toBe(1);
  await button("Record").click();
  await expect(button("Stop")).toBeVisible();
  await page.goBack();
  await expect.poll(active).toBe(false);
  await page.goForward();
  await expect(button("Record")).toBeVisible();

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
  await expect(page.getByRole("alert")).toContainText(
    "Check microphone access",
  );
  await expect(page.getByLabel("Caller message")).toBeEditable();
  await button("End").click();
  await expect(button("Run again")).toBeVisible({ timeout: 10000 });
  expect(sends).toBe(1);
});
