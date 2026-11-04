import { expect, test, type Page } from "@playwright/test";

import type { HarnessSnapshot } from "./harness";

const origin = "http://127.0.0.1:18728";
const fixture = "/tests/browser/harness.html";
const unexpectedNetwork = new WeakMap<Page, string[]>();
const expectedNetwork = new WeakMap<Page, string[]>();
const expectedPrivacy = new WeakMap<Page, string[]>();

test.beforeAll(async ({ browser }) => {
  console.log(`Synthetic browser version: ${browser.version()}`);
});

async function snapshot(page: Page): Promise<HarnessSnapshot> {
  return page.evaluate(() => window.mediaHarness.snapshot());
}

test.beforeEach(async ({ page, context }) => {
  const blocked: string[] = [];
  let loading = true;
  unexpectedNetwork.set(page, blocked);
  expectedNetwork.set(page, []);
  expectedPrivacy.set(page, []);
  await context.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const module =
      url.pathname === fixture ||
      url.pathname.startsWith("/tests/browser/") ||
      url.pathname.startsWith("/src/media/") ||
      url.pathname.startsWith("/node_modules/.vite/deps/") ||
      url.pathname === "/node_modules/vite/dist/client/env.mjs" ||
      url.pathname.startsWith("/@vite/") ||
      url.pathname.startsWith("/@fs/");
    if (
      loading &&
      url.origin === origin &&
      request.method() === "GET" &&
      module
    ) {
      await route.continue();
    } else {
      blocked.push(`${request.method()}:${url.pathname}`);
      await route.abort();
    }
  });
  await context.routeWebSocket("**/*", (socket) => {
    blocked.push("websocket");
    socket.close();
  });
  await page.goto(fixture);
  await expect
    .poll(() => page.evaluate(() => !!window.mediaHarness))
    .toBe(true);
  loading = false;
});

test.afterEach(async ({ page }) => {
  if (!page.isClosed()) {
    await page
      .getByRole("button", { name: "Dispose media", exact: true })
      .click();
    await expect
      .poll(async () => (await snapshot(page)).microphone.status)
      .toBe("disposed");
    const state = await snapshot(page);
    expect(state.tracks.every((track) => track.state === "ended")).toBe(true);
    expect(state.previewAttached).toBe(false);
    expect(state.subscriptions).toBe(0);
    expect(state.violations).toEqual(expectedPrivacy.get(page));
    expect(
      await page.evaluate(() => localStorage.length + sessionStorage.length),
    ).toBe(0);
    expect(await page.context().cookies()).toEqual([]);
  }
  expect(unexpectedNetwork.get(page)).toEqual(expectedNetwork.get(page));
});

test("requires a trusted student click and publishes only the synthetic microphone", async ({
  page,
}) => {
  expect((await snapshot(page)).captures).toEqual([]);
  expect(
    await page.evaluate(() => window.mediaHarness.attemptUntrustedStart()),
  ).toBe("user_gesture_required");
  expect((await snapshot(page)).captures).toEqual([]);
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  const state = await snapshot(page);
  expect(state.captures).toEqual([{ audio: true, video: false }]);
  expect(state.attempts).toEqual([{ kind: "audio", source: "microphone" }]);
  expect(state.camera.status).toBe("off");
  expect(state.previewAttached).toBe(false);
  expect(state.violationSources).toEqual([]);
  expect(state.violations).toEqual([]);
});

test("keyboard activation supplies the trusted click needed to start microphone capture", async ({
  page,
}) => {
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  expect((await snapshot(page)).captures).toEqual([
    { audio: true, video: false },
  ]);
  expect((await snapshot(page)).attempts).toEqual([
    { kind: "audio", source: "microphone" },
  ]);
});

test("keeps opted-in camera local and releases it without disrupting audio", async ({
  page,
}) => {
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  await page
    .getByRole("button", { name: "Opt in to local camera", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).camera.status)
    .toBe("active");
  const active = await snapshot(page);
  expect(active.previewAttached).toBe(true);
  expect(active.attempts).toEqual([{ kind: "audio", source: "microphone" }]);
  expect(active.captures).toEqual([
    { audio: true, video: false },
    { audio: false, video: true },
  ]);
  await page
    .getByRole("button", { name: "Turn camera off", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).camera.status)
    .toBe("off");
  const stopped = await snapshot(page);
  expect(stopped.previewAttached).toBe(false);
  expect(
    stopped.tracks
      .filter((track) => track.kind === "video")
      .every((track) => track.state === "ended"),
  ).toBe(true);
  expect(stopped.microphone.status).toBe("active");
  expect(stopped.violations).toEqual([]);
});

test("handles actual Chromium microphone denial without requesting a camera", async ({
  page,
  context,
}) => {
  await context.clearPermissions();
  await context.grantPermissions(["camera"], { origin });
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.error)
    .toBe("microphone_denied");
  const state = await snapshot(page);
  expect(state.publications).toBe(0);
  expect(state.tracks).toEqual([]);
  expect(state.captures).toEqual([{ audio: true, video: false }]);
});

test("camera denial leaves the audio-only session available", async ({
  page,
  context,
}) => {
  await context.clearPermissions();
  await context.grantPermissions(["microphone"], { origin });
  await page
    .getByRole("button", { name: "Opt in to local camera", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).camera.error)
    .toBe("camera_denied");
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  expect((await snapshot(page)).previewAttached).toBe(false);
  expect((await snapshot(page)).attempts).toEqual([
    { kind: "audio", source: "microphone" },
  ]);
});

test("deduplicates starts and reconnection, then replaces media without a second publication", async ({
  page,
}) => {
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await page.evaluate(() => window.mediaHarness.emit("reconnecting"));
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("reconnecting");
  await page.evaluate(() => window.mediaHarness.emit("reconnected"));
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  expect((await snapshot(page)).publications).toBe(1);
  expect((await snapshot(page)).captures).toHaveLength(1);
  await page
    .getByRole("button", { name: "Replace microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).captures)
    .toHaveLength(2);
  await expect
    .poll(async () => (await snapshot(page)).tracks[0].state)
    .toBe("ended");
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  const replaced = await snapshot(page);
  expect(replaced.publications).toBe(1);
  expect(replaced.replacements).toBeGreaterThan(0);
  expect(replaced.tracks[0].state).toBe("ended");
  expect(replaced.tracks[1].state).toBe("live");
  await page
    .getByRole("button", { name: "Mute microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.muted)
    .toBe(true);
  expect((await snapshot(page)).tracks[1].enabled).toBe(false);
  await page
    .getByRole("button", { name: "Unmute microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.muted)
    .toBe(false);
  expect((await snapshot(page)).captures).toHaveLength(2);
});

test("hardware loss and room disconnect release owned media", async ({
  page,
}) => {
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  await page.evaluate(() => window.mediaHarness.endMicrophoneHardware());
  await expect
    .poll(async () => (await snapshot(page)).microphone.error)
    .toBe("microphone_ended");
  expect((await snapshot(page)).activePublication).toBe(false);
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.status)
    .toBe("active");
  await page.evaluate(() => window.mediaHarness.emit("disconnected"));
  await expect
    .poll(async () =>
      (await snapshot(page)).tracks.every((track) => track.state === "ended"),
    )
    .toBe(true);
  expect((await snapshot(page)).activePublication).toBe(false);
});

for (const mode of ["video", "display-audio"] as const) {
  test(`rejects a prohibited ${mode} track before any publication`, async ({
    page,
  }) => {
    await page.evaluate(
      (value) => window.mediaHarness.setCaptureMode(value),
      mode,
    );
    await page
      .getByRole("button", { name: "Start microphone", exact: true })
      .click();
    await expect
      .poll(async () => (await snapshot(page)).microphone.error)
      .toBe("invalid_microphone");
    const state = await snapshot(page);
    expect(state.attempts).toEqual([]);
    expect(state.tracks.every((track) => track.state === "ended")).toBe(true);
    expect(state.violations).toEqual([]);
  });
}

test("exposes no generic camera/screen publication capability", async ({
  page,
}) => {
  for (const method of [
    "publishTrack",
    "publishCamera",
    "publishScreen",
  ] as const) {
    expect(
      await page.evaluate(
        (name) => window.mediaHarness.attemptPublication(name),
        method,
      ),
    ).toBe("blocked");
  }
  expect((await snapshot(page)).captures).toEqual([]);
  expect((await snapshot(page)).attempts).toEqual([]);
});

test("publication failure stops tracks and exposes only a fixed error", async ({
  page,
}) => {
  await page.evaluate(() => window.mediaHarness.setPublicationFailure(true));
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect
    .poll(async () => (await snapshot(page)).microphone.error)
    .toBe("publication_failed");
  const state = await snapshot(page);
  expect(state.tracks.every((track) => track.state === "ended")).toBe(true);
  expect(JSON.stringify(state)).not.toContain(
    "SYNTHETIC_PRIVATE_PUBLICATION_DETAIL",
  );
  expect(state.activePublication).toBe(false);
});

test("camera off and disposal stop permission results that arrive late", async ({
  page,
}) => {
  await page.evaluate(() => window.mediaHarness.deferNextCapture());
  await page
    .getByRole("button", { name: "Opt in to local camera", exact: true })
    .click();
  await expect.poll(async () => (await snapshot(page)).tracks.length).toBe(1);
  await page
    .getByRole("button", { name: "Turn camera off", exact: true })
    .click();
  await page.evaluate(() => window.mediaHarness.releaseCapture());
  await expect
    .poll(async () =>
      (await snapshot(page)).tracks.every((track) => track.state === "ended"),
    )
    .toBe(true);
  expect((await snapshot(page)).previewAttached).toBe(false);
  expect((await snapshot(page)).camera.status).toBe("off");
  await page.evaluate(() => window.mediaHarness.deferNextCapture());
  await page
    .getByRole("button", { name: "Start microphone", exact: true })
    .click();
  await expect.poll(async () => (await snapshot(page)).tracks.length).toBe(2);
  await page
    .getByRole("button", { name: "Dispose media", exact: true })
    .click();
  await page.evaluate(() => window.mediaHarness.releaseCapture());
  await expect
    .poll(async () =>
      (await snapshot(page)).tracks.every((track) => track.state === "ended"),
    )
    .toBe(true);
  expect((await snapshot(page)).attempts).toEqual([]);
});

test("privacy tripwires actively reject storage, capture, recording and network paths", async ({
  page,
}) => {
  const expected = [
    "network",
    "storage",
    "capture",
    "recording",
    "storage",
    "storage",
    "storage",
    "storage",
  ];
  for (const kind of [
    "network",
    "storage",
    "capture",
    "recording",
    "cookie",
    "storage-assignment",
    "indexeddb",
    "cache",
  ] as const) {
    expect(
      await page.evaluate(
        (value) => window.mediaHarness.exerciseGuard(value),
        kind,
      ),
    ).toEqual([
      kind === "network" || kind === "capture" || kind === "recording"
        ? kind
        : "storage",
    ]);
  }
  expect((await snapshot(page)).violations).toEqual(expected);
  expectedPrivacy.set(page, expected);
  await page.evaluate(() => window.mediaHarness.requestSameOriginImage());
  await expect
    .poll(() => unexpectedNetwork.get(page))
    .toEqual(["GET:/src/media/synthetic-upload"]);
  expectedNetwork.set(page, ["GET:/src/media/synthetic-upload"]);
});
