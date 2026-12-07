import { expect, test, type Page } from "@playwright/test";

// Camera feedback isolation (#42): real MediaPipe worker and model on Chromium's
// synthetic camera. Only same-origin requests, microphone-only publication, no
// storage or uploads, and cleanup of camera and worker on pause, end and leave.

const offOrigin: string[] = [];

test.beforeEach(async ({ context, baseURL }) => {
  offOrigin.length = 0;
  const origin = new URL(baseURL!).origin;
  await context.route("**/*", (route) => {
    const url = route.request().url();
    if (new URL(url).origin !== origin) {
      offOrigin.push(new URL(url).host);
      return route.abort();
    }
    return route.continue();
  });
});

async function open(page: Page, query = "") {
  await page.goto(`/tests/browser/camera.html${query}`);
  await expect(
    page.getByRole("heading", { name: "Camera feedback (optional)" }),
  ).toBeVisible();
}

const snapshot = (page: Page) =>
  page.evaluate(() => window.cameraHarness.snapshot());

async function enableAndCalibrate(page: Page) {
  await page.getByRole("button", { name: "Turn on camera" }).click();
  // The real model loads in the worker; slow CI machines need longer.
  await expect(page.getByRole("button", { name: "Calibrate" })).toBeVisible({
    timeout: 45_000,
  });
  await page.getByRole("button", { name: "Calibrate" }).click();
}

async function startInterview(page: Page) {
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await expect
    .poll(async () => (await snapshot(page)).publications, { timeout: 15_000 })
    .toEqual([{ kind: "audio", source: "microphone" }]);
}

test("analyzes locally through pause, resume and end, and sends only numbers", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await open(page, "?face=1");
  await enableAndCalibrate(page);
  await expect(page.getByText("Camera feedback is ready.")).toBeVisible({
    timeout: 10_000,
  });
  await startInterview(page);
  await page.evaluate(() => {
    window.cameraHarness.status({ activity: "speaking", phase: "open" });
  });
  await page.waitForTimeout(1_000);
  await page.evaluate(() => {
    window.cameraHarness.status({ activity: "listening", phase: "open" });
  });
  await page.waitForTimeout(2_000);
  await page.evaluate(() => {
    window.cameraHarness.status({ activity: "thinking", phase: "open" });
    window.cameraHarness.studentCaption("mw-2");
  });
  // The fps readout appears after the first ten seconds of sampling. Polling the
  // snapshot prints the camera state if this ever fails.
  await expect
    .poll(async () => (await snapshot(page)).camera, { timeout: 30_000 })
    .toMatchObject({ status: "running", fps: expect.any(Number) });
  await expect(page.getByText(/frames per second/)).toBeVisible();
  const running = await snapshot(page);
  expect(running.camera.status).toBe("running");
  const fps = running.camera.fps!;
  // Sampling ran; device rates are measured on real devices, and the 3 fps
  // product minimum is covered by the unit tests.
  expect(fps, JSON.stringify(running.camera)).toBeGreaterThan(0);
  test
    .info()
    .annotations.push({ type: "camera-fps", description: String(fps) });

  await page.evaluate(() =>
    window.cameraHarness.status({ paused: true, activity: "paused" }),
  );
  await expect
    .poll(async () => (await snapshot(page)).camera.status)
    .toBe("paused");
  const paused = await snapshot(page);
  expect(paused.videoTracksEnded).toBe(true);
  expect(paused.worker.terminated).toBe(paused.worker.created);

  await page.getByRole("button", { name: "Resume interview" }).click();
  await expect
    .poll(async () => (await snapshot(page)).camera.status, {
      timeout: 20_000,
    })
    .toBe("running");
  await page.evaluate(() =>
    window.cameraHarness.status({
      paused: false,
      activity: "speaking",
      phase: "close",
    }),
  );
  await page.waitForTimeout(1_000);
  await page.evaluate(() =>
    window.cameraHarness.status({
      activity: "ended",
      phase: "ended",
      reason: "completed",
    }),
  );
  await expect
    .poll(async () => (await snapshot(page)).camera.status)
    .toBe("finished");
  const ended = await snapshot(page);
  expect(ended.videoTracksEnded).toBe(true);
  expect(ended.worker.terminated).toBe(ended.worker.created);
  expect(ended.worker.created).toBe(2);

  const reply = await page.evaluate(() => window.cameraHarness.agentRequest());
  const metrics = JSON.parse(reply!);
  expect(Object.keys(metrics).sort()).toEqual([
    "answers",
    "closingSmileShare",
    "greetingSmileShare",
    "interviewId",
    "overall",
    "schemaVersion",
  ]);
  expect(metrics.overall.samples).toBeGreaterThan(0);
  expect(
    metrics.answers.map((answer: { segmentId: string }) => answer.segmentId),
  ).toEqual(["mw-2"]);
  expect(reply!.length).toBeLessThanOrEqual(15_000);
  expect(reply).not.toMatch(/data:image|landmark|blendshape|frame/i);

  await page.evaluate(() => window.cameraHarness.dispose());
  expect(await page.evaluate(() => window.cameraHarness.agentRequest())).toBe(
    "{}",
  );
  const final = await snapshot(page);
  expect(final.publications).toEqual([{ kind: "audio", source: "microphone" }]);
  expect(final.violations).toEqual([]);
  expect(offOrigin).toEqual([]);
});

test("a camera that never sees a face does not block the interview", async ({
  page,
}) => {
  // The real model loads and runs on the test machine's CPU.
  test.setTimeout(90_000);
  await open(page);
  await enableAndCalibrate(page);
  await expect(
    page.getByText("We could not see your face clearly."),
  ).toBeVisible({
    timeout: 10_000,
  });
  const calibrated = await snapshot(page);
  // Real frames were analyzed by the real model in the worker (at any CPU speed).
  expect(calibrated.worker.samples, JSON.stringify(calibrated)).toBeGreaterThan(
    0,
  );
  await startInterview(page);
  await expect
    .poll(async () => (await snapshot(page)).camera, { timeout: 15_000 })
    .toMatchObject({ status: "unavailable", reason: "calibration" });
  const after = await snapshot(page);
  expect(after.videoTracksEnded).toBe(true);
  expect(after.worker.terminated).toBe(after.worker.created);
  expect(await page.evaluate(() => window.cameraHarness.agentRequest())).toBe(
    "{}",
  );
  expect(after.violations).toEqual([]);
  expect(offOrigin).toEqual([]);
  await page.evaluate(() => window.cameraHarness.dispose());
});

test("a denied camera shows the unavailable state and the interview starts", async ({
  page,
}) => {
  await open(page, "?deny=1");
  await page.getByRole("button", { name: "Turn on camera" }).click();
  await expect(
    page.getByText("Camera permission was not granted", { exact: false }),
  ).toBeVisible();
  await startInterview(page);
  const after = await snapshot(page);
  expect(after.camera).toMatchObject({
    status: "unavailable",
    reason: "denied",
  });
  expect(after.worker.created).toBe(0);
  expect(after.violations).toEqual([]);
  expect(offOrigin).toEqual([]);
  await page.evaluate(() => window.cameraHarness.dispose());
});
