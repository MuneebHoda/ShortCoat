import { expect, test, type Page, type TestInfo } from "@playwright/test";
import type { PublicConfig } from "../../src/config/client";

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

async function open(page: Page) {
  const requests: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    requests.push(path);
    if (path === "/api/config") await route.fulfill({ json: configuration });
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
  await expect(
    page.getByRole("button", { name: "Traditional", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  const baseline = requests.slice();
  await page.evaluate(() => {
    const violations: string[] = [];
    Object.defineProperty(window, "landingViolations", {
      value: violations,
      configurable: true,
    });
    const block = (kind: string): never => {
      violations.push(kind);
      throw new Error("Landing preview boundary.");
    };
    window.fetch = async () => block("fetch");
    XMLHttpRequest.prototype.send = () => block("xhr");
    Storage.prototype.setItem = () => block("storage");
    IDBFactory.prototype.open = () => block("indexeddb");
    if (typeof CacheStorage !== "undefined")
      CacheStorage.prototype.open = () => block("cache");
    Object.defineProperty(navigator, "sendBeacon", {
      value: () => block("beacon"),
      configurable: true,
    });
    if (navigator.mediaDevices) {
      navigator.mediaDevices.getUserMedia = async () => block("capture");
      navigator.mediaDevices.getDisplayMedia = async () =>
        block("display-capture");
    }
    for (const kind of [
      "WebSocket",
      "RTCPeerConnection",
      "MediaRecorder",
      "ImageCapture",
    ])
      Object.defineProperty(window, kind, {
        configurable: true,
        value: class {
          constructor() {
            block(kind);
          }
        },
      });
    if (navigator.serviceWorker)
      navigator.serviceWorker.register = async () => block("service-worker");
  });
  return async () => {
    expect(requests).toEqual(baseline);
    expect(errors).toEqual([]);
    expect(
      await page.evaluate(
        () =>
          (window as unknown as { landingViolations: string[] })
            .landingViolations,
      ),
    ).toEqual([]);
    expect(
      await page.evaluate(() => ({
        local: localStorage.length,
        session: sessionStorage.length,
      })),
    ).toEqual({ local: 0, session: 0 });
  };
}

async function screenshot(page: Page, info: TestInfo, name: string) {
  await page.screenshot({
    path: info.outputPath(`${name}.png`),
    fullPage: true,
  });
}
async function fits(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  const content = page.locator(".studio-scene");
  expect(
    await content.evaluate((node) => node.getBoundingClientRect().width),
  ).toBeGreaterThan(150);
  expect(
    await page
      .locator(
        ".studio-progress button, .studio-controls button, .studio-styles button",
      )
      .evaluateAll((buttons) =>
        buttons.every((button) => button.scrollWidth <= button.clientWidth + 1),
      ),
  ).toBe(true);
  expect(
    await page.locator(".landing-heading-accent").evaluate((heading) => {
      const text = heading.firstChild;
      const start = text?.textContent?.indexOf("interview") ?? -1;
      if (!text || start < 0) return false;
      const word = document.createRange();
      word.setStart(text, start);
      word.setEnd(text, start + "interview".length);
      return word.getClientRects().length === 1;
    }),
  ).toBe(true);
}
const scene = (page: Page, name: string) =>
  page.locator(".studio-scene").getByRole("heading", { name, exact: true });

async function useStaticGraphics(page: Page) {
  // Fake-clock timeline tests must not replay hundreds of GPU frames. Exercise
  // the supported SVG capability path here; fluid.spec.ts tests real graphics.
  // Motion remains enabled, so all sample timers and controls stay unchanged.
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
}

test("public landing modes and manual sample stay local and show illustrative feedback", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const verify = await open(page);
  await screenshot(page, info, "landing-desktop");
  await page.getByRole("button", { name: "Explore the sample" }).click();
  await expect(page.locator("#interview-sample")).toBeFocused();
  const initial = await page.locator(".studio-copy").innerText();
  await page.getByRole("button", { name: "Behavioral", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Behavioral", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  expect(await page.locator(".studio-copy").innerText()).not.toBe(initial);
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(scene(page, "Example response")).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(scene(page, "Reflection")).toBeVisible();
  await expect(
    page.getByText("Illustrative coaching · not an assessment", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Next", exact: true }),
  ).toBeDisabled();
  await screenshot(page, info, "landing-reflection-desktop");
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect(scene(page, "Example response")).toBeVisible();
  await page
    .getByRole("button", { name: "Situational/Ethics", exact: true })
    .click();
  await expect(scene(page, "Prompt")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Back", exact: true }),
  ).toBeDisabled();
  await expect(
    page.getByRole("link", { name: "Pilot sign-in", exact: true }),
  ).toHaveAttribute("href", "/sign-in");
  await expect(
    page.getByText(/interview access remains on hold/i),
  ).toBeVisible();
  await verify();
});

test("the 12-second sample stops once and rapid controls replace old timers", async ({
  page,
}) => {
  await useStaticGraphics(page);
  await page.clock.install();
  const verify = await open(page);
  await expect(page.locator(".landing-studio-presence")).toHaveAttribute(
    "data-renderer",
    "fallback",
  );
  await page.getByRole("button", { name: "Explore the sample" }).click();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toBeVisible();
  await page.clock.runFor(4000);
  await expect(scene(page, "Example response")).toBeVisible();
  await page
    .getByRole("button", { name: "Pause preview", exact: true })
    .click();
  await page.clock.runFor(8000);
  await expect(scene(page, "Example response")).toBeVisible();
  await page
    .getByRole("button", { name: "Replay preview", exact: true })
    .click();
  await expect(scene(page, "Prompt")).toBeVisible();
  await page.clock.runFor(4000);
  await expect(scene(page, "Example response")).toBeVisible();
  await page.clock.runFor(4000);
  await expect(scene(page, "Reflection")).toBeVisible();
  await page.clock.runFor(4000);
  await expect(page.locator(".studio-status")).toContainText(
    "Preview complete.",
  );
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await page.clock.runFor(12000);
  await expect(scene(page, "Reflection")).toBeVisible();
  await page
    .getByRole("button", { name: "Replay preview", exact: true })
    .click();
  await page.getByRole("button", { name: "Traditional", exact: true }).click();
  await page.clock.runFor(8000);
  await expect(scene(page, "Prompt")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await verify();
});

test("the hero starts the selected sample from Prompt and explicit actions replace its run", async ({
  page,
}) => {
  await useStaticGraphics(page);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
  const verify = await open(page);
  // Keep this test about timing. Full-page captures can resize/scroll the page;
  // the compact layout suite captures every scene separately.
  await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));
  const hero = page.getByRole("button", {
    name: "Explore the sample",
    exact: true,
  });
  const pause = page.getByRole("button", {
    name: "Pause preview",
    exact: true,
  });
  await expect(pause).toHaveCount(0);
  await page.clock.runFor(12000);
  await expect(scene(page, "Prompt")).toBeVisible();
  await page.getByRole("button", { name: "Behavioral", exact: true }).click();
  await page
    .getByRole("group", { name: "Sample scenes" })
    .getByRole("button", { name: "Reflection", exact: true })
    .click();
  await hero.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#interview-sample")).toBeFocused();
  await expect(
    page.getByRole("button", { name: "Behavioral", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(scene(page, "Prompt")).toBeVisible();
  await expect(pause).toBeVisible();
  await page.clock.runFor(4000);
  await expect(scene(page, "Example response")).toBeVisible();
  await hero.click();
  await expect(scene(page, "Prompt")).toBeVisible();
  await expect(pause).toBeVisible();
  await page.clock.runFor(3999);
  await expect(scene(page, "Prompt")).toBeVisible();
  await page.clock.runFor(1);
  await expect(scene(page, "Example response")).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(scene(page, "Reflection")).toBeVisible();
  await expect(pause).toHaveCount(0);
  await page.clock.runFor(12000);
  await expect(scene(page, "Reflection")).toBeVisible();
  await hero.click();
  await expect(pause).toBeVisible();
  await page.getByRole("button", { name: "Traditional", exact: true }).click();
  await page.clock.runFor(12000);
  await expect(scene(page, "Prompt")).toBeVisible();
  await expect(pause).toHaveCount(0);
  await hero.click();
  await expect(pause).toBeVisible();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(pause).toHaveCount(0);
  await page.clock.runFor(12000);
  await expect(scene(page, "Prompt")).toBeVisible();
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expect(
    page.getByRole("button", { name: "Play preview", exact: true }),
  ).toBeEnabled();
  await expect(pause).toHaveCount(0);
  await expect(page.locator("audio, video, iframe")).toHaveCount(0);
  await verify();
});

test("hidden and offscreen samples pause without automatically restarting", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 500 });
  const verify = await open(page);
  await page.getByRole("button", { name: "Explore the sample" }).click();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toBeVisible();
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      value: "hidden",
    });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      value: "visible",
    });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(
    page.getByRole("button", { name: "Play preview", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Play preview", exact: true }).click();
  await page.evaluate(() => {
    // The compact landing needs test-only space to move the entire studio offscreen.
    const spacer = document.createElement("div");
    spacer.style.height = "120vh";
    document.body.append(spacer);
    window.scrollTo(0, document.documentElement.scrollHeight);
  });
  await expect(page.locator(".studio")).not.toHaveClass(/is-playing/);
  await page.locator("#interview-sample").scrollIntoViewIfNeeded();
  await expect(
    page.getByRole("button", { name: "Play preview", exact: true }),
  ).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "Pause preview", exact: true }),
  ).toHaveCount(0);
  await verify();
});

for (const width of [320, 375, 768, 1440])
  test(`landing remains readable at ${width}px with manual reduced-motion controls`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    const verify = await open(page);
    await page.getByRole("button", { name: "Explore the sample" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.locator("#interview-sample")).toBeFocused();
    await page.getByRole("button", { name: "Behavioral", exact: true }).focus();
    await page.keyboard.press("Enter");
    await expect(
      page.getByRole("button", { name: "Behavioral", exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      page.getByRole("button", { name: "Play preview", exact: true }),
    ).toBeDisabled();
    await page.getByRole("button", { name: "Next", exact: true }).click();
    await page.getByRole("button", { name: "Next", exact: true }).click();
    await expect(scene(page, "Reflection")).toBeVisible();
    await fits(page);
    if (width === 375) await screenshot(page, info, "landing-mobile");
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "200%";
    });
    await fits(page);
    await page
      .getByRole("button", { name: "Replay preview", exact: true })
      .click();
    await expect(scene(page, "Prompt")).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Pause preview", exact: true }),
    ).toHaveCount(0);
    if (width === 320) await screenshot(page, info, "landing-enlarged-mobile");
    await verify();
  });
