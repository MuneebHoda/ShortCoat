import { expect, test, type Locator, type Page } from "@playwright/test";
import type { PublicConfig } from "../../src/config/client";
import { readAnalyticsType } from "./analytics";

// This suite exercises real WebGL. First paint compiles shaders and builds the
// environment map, which software rendering on GPU-less CI runners can finish
// after the default 5-second expectation. Real graphics gets its own budget;
// no readiness, privacy or disposal check is removed. Other suites keep the
// default 20-second budget; graphics.ts covers tests that do not assert 3D.
test.describe.configure({ timeout: 30_000 });
const painted = (locator: Locator) =>
  expect(locator).toHaveAttribute("data-renderer", "ready", {
    timeout: 15_000,
  });

const configuration: PublicConfig = {
  appName: "ShortCoat",
  personaName: "Dr. Morgan",
  specialties: [
    { id: "internal-medicine", name: "Internal Medicine", status: "active" },
  ],
  styles: [
    { id: "traditional", name: "Traditional" },
    { id: "behavioral", name: "Behavioral" },
    { id: "situational_ethics", name: "Situational/Ethics" },
  ],
  targetMinutesOptions: [15, 30],
  features: {
    mockMode: false,
    eyeTrackingEnabled: false,
    showDomainScores: false,
    showWeightedAverage: false,
    showGlobalRating: false,
  },
};

// Since #114 the production app sends a signed-out visitor from /setup to
// sign-in. Tests that visit the animated setup preview open the mock-mode app,
// whose previews send no analytics at all.
async function open(page: Page, { preview = false } = {}) {
  const served = preview
    ? {
        ...configuration,
        features: { ...configuration.features, mockMode: true },
      }
    : configuration;
  const counted = preview ? [] : ["visit"];
  const requests: { url: string; method: string; type: string }[] = [];
  const errors: string[] = [];
  const events: string[] = [];
  page.on("request", (request) =>
    requests.push({
      url: request.url(),
      method: request.method(),
      type: request.resourceType(),
    }),
  );
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    const violations: string[] = [];
    Object.assign(window, { fluidPrivacyViolations: violations });
    const block = (operation: string): never => {
      violations.push(operation);
      throw new Error("Synthetic spatial UI privacy boundary");
    };
    Storage.prototype.setItem = () => block("storage");
    IDBFactory.prototype.open = () => block("indexeddb");
    if (typeof CacheStorage !== "undefined")
      CacheStorage.prototype.open = () => block("cache");
    Object.defineProperty(navigator, "sendBeacon", {
      configurable: true,
      value: () => block("beacon"),
    });
    if (navigator.mediaDevices) {
      navigator.mediaDevices.getUserMedia = async () => block("microphone");
      navigator.mediaDevices.getDisplayMedia = async () => block("screen");
    }
    for (const name of ["RTCPeerConnection", "MediaRecorder", "ImageCapture"])
      Object.defineProperty(window, name, {
        configurable: true,
        value: class {
          constructor() {
            block(name);
          }
        },
      });
    if (navigator.serviceWorker)
      navigator.serviceWorker.register = async () => block("service-worker");
  });
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/events") {
      events.push(readAnalyticsType(route.request()));
      await route.fulfill({ json: { schemaVersion: 1, code: "accepted" } });
    } else if (path === "/api/config") await route.fulfill({ json: served });
    else if (path === "/api/auth/me")
      await route.fulfill({
        status: 401,
        json: { code: "unauthorized", message: "Sign in is required." },
      });
    else await route.abort("blockedbyclient");
  });
  const session = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/auth/me",
  );
  await page.goto("/");
  await session;
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: "Find your voice before interview day.",
    }),
  ).toBeVisible();
  await expect.poll(() => events).toEqual(counted);
  const initialApi = requests.filter((request) =>
    new URL(request.url).pathname.startsWith("/api/"),
  );
  const initialCount = requests.length;
  return async () => {
    expect(errors).toEqual([]);
    expect(events).toEqual(counted);
    expect(
      requests.filter((request) =>
        new URL(request.url).pathname.startsWith("/api/"),
      ),
    ).toEqual(initialApi);
    // Lazy renderer modules and the existing page icon are first-party assets.
    // Same-origin fetch/XHR, telemetry and arbitrary assets are not exempted.
    for (const request of requests.slice(initialCount)) {
      const url = new URL(request.url);
      expect(url.origin).toBe(new URL(page.url()).origin);
      expect(request.method).toBe("GET");
      const staticAsset =
        ["script", "stylesheet"].includes(request.type) ||
        (request.type === "other" &&
          url.pathname === "/favicon.svg" &&
          url.search === "");
      expect(staticAsset, JSON.stringify(request)).toBe(true);
    }
    expect(
      requests.every(
        (request) => new URL(request.url).origin === new URL(page.url()).origin,
      ),
    ).toBe(true);
    expect(
      await page.evaluate(() => ({
        violations: (window as unknown as { fluidPrivacyViolations: string[] })
          .fluidPrivacyViolations,
        local: localStorage.length,
        session: sessionStorage.length,
      })),
    ).toEqual({ violations: [], local: 0, session: 0 });
    await expect(page.locator("audio, video, iframe")).toHaveCount(0);
  };
}

const presence = (page: Page) => page.locator(".landing-studio-presence");
const motion = (page: Page) =>
  page.getByRole("switch", { name: "Motion", exact: true });

async function leavePractice(page: Page) {
  await page
    .getByRole("button", { name: "Exit practice", exact: true })
    .click();
  await page
    .getByRole("dialog", { name: "Leave practice?", exact: true })
    .getByRole("button", { name: "Leave practice", exact: true })
    .click();
}

test("3D sculpture has keyboard alternatives and remains presentation-only", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const verify = await open(page);
  await painted(presence(page));
  await expect(page.locator("canvas")).toHaveCount(1);
  await expect(page.locator("canvas")).toHaveAttribute("aria-hidden", "true");
  for (const control of [
    motion(page),
    page.getByRole("button", { name: "Rotate sculpture", exact: true }),
    page.getByRole("button", { name: "Ripple sculpture", exact: true }),
    page.getByRole("button", { name: "Reset sculpture", exact: true }),
  ]) {
    const bounds = await control.boundingBox();
    expect(bounds?.width).toBeGreaterThanOrEqual(44);
    expect(bounds?.height).toBeGreaterThanOrEqual(44);
  }
  for (const [name, attribute] of [
    ["Rotate sculpture", "data-rotation"],
    ["Ripple sculpture", "data-ripple"],
  ] as const) {
    const button = page.getByRole("button", { name, exact: true });
    await expect(button).toBeEnabled();
    const initial = await presence(page).getAttribute(attribute);
    expect(initial).not.toBeNull();
    await button.focus();
    await expect(button).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(presence(page)).not.toHaveAttribute(attribute, initial!);
  }
  const reset = page.getByRole("button", {
    name: "Reset sculpture",
    exact: true,
  });
  await reset.focus();
  await page.keyboard.press("Enter");
  await expect(presence(page)).toHaveAttribute("data-rotation", "0");
  await page.getByRole("button", { name: "Explore the sample" }).click();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Behavioral", exact: true }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(
    page.locator(".studio-scene").getByRole("heading", {
      name: "Example response",
      exact: true,
    }),
  ).toBeVisible();
  await verify();
});

test("motion off pauses playback and remains in memory across routes without resuming", async ({
  page,
}) => {
  const verify = await open(page, { preview: true });
  await expect(motion(page)).toBeChecked();
  await page.getByRole("button", { name: "Explore the sample" }).click();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toBeVisible();
  await motion(page).click();
  await expect(motion(page)).not.toBeChecked();
  await expect(presence(page)).toHaveAttribute("data-motion", "paused");
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Practice setup", exact: true }).click();
  await expect(motion(page)).not.toBeChecked();
  await expect(page.locator("canvas")).toHaveCount(0);
  await leavePractice(page);
  await expect(motion(page)).not.toBeChecked();
  await expect(presence(page)).toHaveAttribute("data-motion", "paused");
  await motion(page).click();
  await expect(motion(page)).toBeChecked();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.locator(".studio-scene").getByRole("heading", {
      name: "Prompt",
      exact: true,
    }),
  ).toBeVisible();
  await verify();
});

test("reduced motion leaves all sample scenes readable without active rendering", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const verify = await open(page);
  await expect(presence(page)).toHaveAttribute("data-motion", "paused");
  await page.getByRole("button", { name: "Explore the sample" }).click();
  await expect(
    page.getByRole("button", { name: "Play preview", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(
    page.locator(".studio-scene").getByRole("heading", {
      name: "Reflection",
      exact: true,
    }),
  ).toBeVisible();
  await expect(presence(page)).toHaveAttribute("data-motion", "paused");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await verify();
});

test("unavailable WebGL falls back while the full manual sample still works", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (
      this: HTMLCanvasElement,
      ...args
    ) {
      if (args[0] === "webgl" || args[0] === "webgl2") return null;
      return original.apply(this, args);
    } as typeof original;
  });
  const verify = await open(page);
  await expect(presence(page)).toHaveAttribute("data-renderer", "fallback");
  await expect(presence(page)).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(
    page.getByText("Illustrative coaching · not an assessment", {
      exact: true,
    }),
  ).toBeVisible();
  await verify();
});

test("forced colors uses a static illustration with native usable controls", async ({
  page,
}) => {
  await page.emulateMedia({ forcedColors: "active" });
  const verify = await open(page);
  await expect(motion(page)).not.toBeChecked();
  await expect(motion(page)).toBeDisabled();
  await expect(presence(page)).toHaveAttribute("data-renderer", "fallback");
  await expect(page.locator("canvas")).toHaveCount(0);
  await expect(presence(page).locator(".sculpture-fallback")).toBeVisible();
  await page
    .getByRole("button", { name: "Rotate sculpture", exact: true })
    .click();
  await expect(presence(page)).not.toHaveAttribute("data-rotation", "0");
  await expect(
    page.getByRole("button", { name: "Ripple sculpture", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(
    page.locator(".studio-scene").getByRole("heading", {
      name: "Example response",
      exact: true,
    }),
  ).toBeVisible();
  await verify();
});

test("WebGL context loss keeps readable content and usable manual controls", async ({
  page,
}) => {
  const verify = await open(page);
  await painted(presence(page));
  const lost = await page.locator("canvas").evaluate((canvas) => {
    const context = (canvas as HTMLCanvasElement).getContext("webgl2");
    const extension = context?.getExtension("WEBGL_lose_context");
    extension?.loseContext();
    return Boolean(extension);
  });
  expect(lost).toBe(true);
  await expect(presence(page)).toHaveAttribute("data-renderer", "fallback");
  await page.getByRole("button", { name: "Behavioral", exact: true }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(
    page.locator(".studio-scene").getByRole("heading", {
      name: "Example response",
      exact: true,
    }),
  ).toBeVisible();
  await verify();
});

test("route changes dispose the old scene and never accumulate canvases", async ({
  page,
}) => {
  // Seven cold WebGL contexts compile shaders across three round trips. Software
  // rendering in CI took 39-50 seconds here, so this test keeps a separate
  // graphics budget; no readiness, privacy or disposal check is skipped.
  test.setTimeout(90_000);
  await page.addInitScript(() => {
    const contexts: WebGL2RenderingContext[] = [];
    Object.assign(window, { fluidGpuContexts: contexts });
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (
      this: HTMLCanvasElement,
      ...args
    ) {
      const context = original.apply(this, args);
      if (
        args[0] === "webgl2" &&
        context instanceof WebGL2RenderingContext &&
        !contexts.includes(context)
      )
        contexts.push(context);
      return context;
    } as typeof original;
  });
  async function singleOwnedContext(count: number) {
    await expect
      .poll(() =>
        page.evaluate(() =>
          (
            window as unknown as {
              fluidGpuContexts: WebGL2RenderingContext[];
            }
          ).fluidGpuContexts.map((context) => context.isContextLost()),
        ),
      )
      .toEqual([...Array<boolean>(count - 1).fill(true), false]);
  }
  const verify = await open(page, { preview: true });
  for (let visit = 0; visit < 3; visit += 1) {
    await painted(presence(page));
    await expect(page.locator("canvas")).toHaveCount(1);
    await singleOwnedContext(visit * 2 + 1);
    await page
      .getByRole("link", { name: "Practice setup", exact: true })
      .click();
    await expect(presence(page)).toHaveCount(0);
    await painted(page.locator(".summary-presence"));
    await expect(page.locator("canvas")).toHaveCount(1);
    await singleOwnedContext(visit * 2 + 2);
    await leavePractice(page);
  }
  await painted(presence(page));
  await expect(page.locator("canvas")).toHaveCount(1);
  await singleOwnedContext(7);
  await verify();
});

test("mobile sculpture permits natural vertical scrolling and pointer cancellation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const verify = await open(page);
  await painted(presence(page));
  const surface = presence(page).locator(".sculpture-surface");
  await surface.scrollIntoViewIfNeeded();
  const bounds = await surface.boundingBox();
  expect(bounds).not.toBeNull();
  const x = bounds!.x + bounds!.width / 2;
  const y = Math.min(650, bounds!.y + bounds!.height / 2);
  const before = await page.evaluate(() => window.scrollY);
  await surface.evaluate((element) => {
    Object.assign(window, { fluidPointerCancels: 0 });
    element.addEventListener("pointercancel", () => {
      const probe = window as unknown as { fluidPointerCancels: number };
      probe.fluidPointerCancels += 1;
    });
  });
  const browser = await page.context().newCDPSession(page);
  await browser.send("Emulation.setTouchEmulationEnabled", {
    enabled: true,
    maxTouchPoints: 1,
  });
  await browser.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x, y, id: 1 }],
  });
  for (let step = 1; step <= 5; step += 1) {
    await browser.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x, y: y - step * 35, id: 1 }],
    });
    await page.evaluate(() => new Promise(requestAnimationFrame));
  }
  await browser.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [],
  });
  await expect
    .poll(() => page.evaluate(() => window.scrollY))
    .toBeGreaterThan(before);
  expect(
    await page.evaluate(
      () =>
        (window as unknown as { fluidPointerCancels: number })
          .fluidPointerCancels,
    ),
  ).toBeGreaterThan(0);
  await browser.detach();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(
    page.locator(".studio-scene").getByRole("heading", {
      name: "Example response",
      exact: true,
    }),
  ).toBeVisible();
  await verify();
});
