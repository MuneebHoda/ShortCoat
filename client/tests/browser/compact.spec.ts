import {
  expect,
  test,
  type Locator,
  type Page,
  type TestInfo,
} from "@playwright/test";
import { writeFile } from "node:fs/promises";
import type { PublicConfig } from "../../src/config/client";
import { readAnalyticsType } from "./analytics";
import { useStaticGraphics } from "./graphics";

// Compact layout tests measure sections, targets and clipping, never 3D
// rendering; see graphics.ts.
test.beforeEach(async ({ page }) => {
  await useStaticGraphics(page);
});

const styles = ["Traditional", "Behavioral", "Situational/Ethics"];
const scenes = ["Prompt", "Example response", "Reflection"];
const panelTitles = {
  Background: "Choose your interview context",
  Format: "Choose your practice mix",
  Personalise: "Add optional context",
};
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

async function open(page: Page, path: string, heading: string) {
  const requests: string[] = [];
  const external: string[] = [];
  const errors: string[] = [];
  const events: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/")) requests.push(url.pathname);
    if (url.hostname !== "127.0.0.1") external.push(url.origin);
  });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", (route) =>
    new URL(route.request().url()).hostname === "127.0.0.1"
      ? route.continue()
      : route.abort("blockedbyclient"),
  );
  await page.route("**/api/**", async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname === "/api/events") {
      events.push(readAnalyticsType(route.request()));
      await route.fulfill({ json: { schemaVersion: 1, code: "accepted" } });
    } else if (pathname === "/api/config")
      await route.fulfill({ json: configuration });
    else if (pathname === "/api/auth/me")
      await route.fulfill({
        status: 401,
        json: { code: "unauthorized", message: "Sign in is required." },
      });
    else await route.abort("blockedbyclient");
  });
  await page.addInitScript(() => {
    const violations: string[] = [];
    Object.assign(window, { compactPrivacyViolations: violations });
    const blocked = (kind: string): never => {
      violations.push(kind);
      throw new Error("Synthetic compact-layout boundary");
    };
    Storage.prototype.setItem = () => blocked("storage");
    IDBFactory.prototype.open = () => blocked("indexeddb");
    if (typeof CacheStorage !== "undefined")
      CacheStorage.prototype.open = () => blocked("cache");
    navigator.mediaDevices.getUserMedia = async () => blocked("capture");
    navigator.mediaDevices.getDisplayMedia = async () => blocked("screen");
    Object.defineProperty(navigator, "sendBeacon", {
      value: () => blocked("beacon"),
    });
    if (navigator.serviceWorker)
      navigator.serviceWorker.register = async () => blocked("service-worker");
  });
  const session = path.includes("demo=1")
    ? undefined
    : page.waitForResponse(
        (response) => new URL(response.url()).pathname === "/api/auth/me",
      );
  const mock = path.includes("demo=1") || path.includes("mock=1");
  const initialEvent = mock
    ? undefined
    : page.waitForResponse(
        (response) => new URL(response.url()).pathname === "/api/events",
      );
  await page.goto(path);
  await session;
  if (initialEvent) await (await initialEvent).finished();
  await expect(
    page.getByRole("heading", { level: 1, name: heading }),
  ).toBeVisible();
  if (!mock) await expect.poll(() => events).toEqual(["visit"]);
  const bootstrap = requests.slice();
  expect(
    bootstrap.every((path) =>
      ["/api/config", "/api/auth/me", "/api/events"].includes(path),
    ),
  ).toBe(true);
  expect(events).toEqual(mock ? [] : ["visit"]);
  if (path.includes("demo=1")) expect(bootstrap).toEqual([]);
  await page.evaluate(() => {
    const blocked = (kind: string): never => {
      (
        window as unknown as { compactPrivacyViolations: string[] }
      ).compactPrivacyViolations.push(kind);
      throw new Error("Synthetic compact-layout boundary");
    };
    window.fetch = async () => blocked("fetch");
    XMLHttpRequest.prototype.send = () => blocked("xhr");
    for (const kind of ["WebSocket", "RTCPeerConnection", "MediaRecorder"])
      Object.defineProperty(window, kind, {
        configurable: true,
        value: class {
          constructor() {
            blocked(kind);
          }
        },
      });
  });
  return async () => {
    expect(requests).toEqual(bootstrap);
    expect(events).toEqual(mock ? [] : ["visit"]);
    expect(external).toEqual([]);
    expect(errors).toEqual([]);
    expect(
      await page.evaluate(() => ({
        violations: (
          window as unknown as { compactPrivacyViolations: string[] }
        ).compactPrivacyViolations,
        storage: [localStorage.length, sessionStorage.length],
      })),
    ).toEqual({ violations: [], storage: [0, 0] });
  };
}

async function measurements(info: TestInfo, name: string, value: unknown) {
  const path = info.outputPath(`${name.replace(/[^a-z0-9-]/gi, "-")}.json`);
  await writeFile(path, JSON.stringify(value, null, 2));
  await info.attach(name, { path, contentType: "application/json" });
}

async function layout(page: Page, info: TestInfo, name: string) {
  const measured = await page.evaluate(() => ({
    width: innerWidth,
    height: innerHeight,
    pageHeight: document.documentElement.scrollHeight,
    pageWidth: document.documentElement.scrollWidth,
    scrollY,
    sections: Array.from(
      document.querySelectorAll(
        ".site-header, .landing-intro, .landing .studio, .landing-journey, .landing-pilot-note, .site-footer",
      ),
    ).map((element) => {
      const box = element.getBoundingClientRect();
      return {
        section: element.className,
        top: box.top + scrollY,
        height: box.height,
      };
    }),
  }));
  expect(measured.pageWidth).toBeLessThanOrEqual(measured.width);
  await measurements(info, `${name}-measurements`, measured);
  return measured;
}

async function screenshot(page: Page, info: TestInfo, name: string) {
  await page.evaluate(() => scrollTo(0, 0));
  await info.attach(name, {
    body: await page.screenshot({
      path: info.outputPath(`${name}.png`),
      fullPage: true,
      animations: "disabled",
    }),
    contentType: "image/png",
  });
}

async function targets(controls: Locator) {
  // Measure each target in one browser task, avoiding serial protocol trips
  // while the independent decorative renderer is active.
  const boxes = await controls.evaluateAll((elements) =>
    elements.map((element) => {
      const box = element.getBoundingClientRect();
      return {
        visible:
          element.getClientRects().length > 0 &&
          getComputedStyle(element).visibility === "visible",
        width: box.width,
        height: box.height,
      };
    }),
  );
  for (const box of boxes) {
    expect(box.visible).toBe(true);
    expect(box.height).toBeGreaterThanOrEqual(44);
    expect(box.width).toBeGreaterThanOrEqual(44);
  }
}

async function unclipped(content: Locator) {
  const clipped = await content.evaluateAll((elements) =>
    elements
      .filter(
        (element) =>
          element.getClientRects().length &&
          (element.scrollWidth > element.clientWidth + 1 ||
            element.scrollHeight > element.clientHeight + 1),
      )
      .map((element) => ({
        tag: element.tagName,
        text: element.textContent?.slice(0, 50),
      })),
  );
  expect(clipped).toEqual([]);
}

for (const viewport of [
  { width: 1440, height: 900, path: "/", name: "1440px" },
  { width: 375, height: 812, path: "/", name: "375px" },
  {
    width: 375,
    height: 812,
    path: "/?mock=1",
    name: "375px with development banner",
  },
]) {
  test(`compact public landing keeps every sample scene readable at ${viewport.name}`, async ({
    page,
  }, info) => {
    await page.setViewportSize({
      width: viewport.width,
      height: viewport.height,
    });
    const verify = await open(
      page,
      viewport.path,
      "Find your voice before interview day.",
    );
    const sample = page.getByRole("region", {
      name: "Your practice room",
    });
    const artifactSuffix = viewport.path.includes("mock=1")
      ? `${viewport.width}-development-preview`
      : String(viewport.width);
    const controls = sample.getByRole("button");
    await screenshot(page, info, `compact-landing-initial-${artifactSuffix}`);
    if (viewport.path.includes("mock=1"))
      await expect(
        page.getByText("Development preview", { exact: true }),
      ).toBeVisible();
    const heights: { style: string; scene: string; pageHeight: number }[] = [];
    if (viewport.width === 1440) {
      await page.evaluate(() => scrollTo(0, 0));
      await expect(
        page.getByRole("button", { name: "Explore the sample", exact: true }),
      ).toBeInViewport({ ratio: 1 });
      await expect(
        page.getByRole("link", { name: "Pilot sign-in", exact: true }),
      ).toBeInViewport({ ratio: 1 });
    }
    for (const style of styles) {
      await sample.getByRole("button", { name: style, exact: true }).focus();
      await page.keyboard.press("Enter");
      await expect(
        sample.getByRole("button", { name: style, exact: true }),
      ).toHaveAttribute("aria-pressed", "true");
      for (const scene of scenes) {
        await sample
          .getByRole("group", { name: "Sample scenes" })
          .getByRole("button", { name: scene, exact: true })
          .focus();
        await page.keyboard.press("Enter");
        await expect(
          sample.getByRole("heading", { name: scene, exact: true }),
        ).toBeVisible();
        await expect(sample.getByRole("status")).toContainText(
          `${style}: ${scene}`,
        );
        await unclipped(
          sample.locator(
            ".studio-scene, .studio-copy, .landing-studio-feedback li, button",
          ),
        );
        const measured = await layout(page, info, `${style}-${scene}`);
        heights.push({ style, scene, pageHeight: measured.pageHeight });
        if (measured.pageHeight > (viewport.width === 1440 ? 1200 : 2000))
          await screenshot(
            page,
            info,
            `over-budget-landing-${artifactSuffix}-${heights.length}`,
          );
        if (viewport.width === 1440) {
          await page.evaluate(() => scrollTo(0, 0));
          await expect
            .poll(() =>
              controls.evaluateAll(
                (elements) =>
                  new Promise<string[]>((resolve) => {
                    if (!elements.length) return resolve([]);
                    const measured = new Map<Element, boolean>();
                    // Native intersection ratios retain ancestor-clipping checks,
                    // while one protocol round trip measures every control.
                    const observer = new IntersectionObserver(
                      (entries) => {
                        for (const entry of entries)
                          measured.set(
                            entry.target,
                            entry.isIntersecting &&
                              entry.intersectionRatio === 1,
                          );
                        if (measured.size !== elements.length) return;
                        observer.disconnect();
                        resolve(
                          elements
                            .filter((element) => !measured.get(element))
                            .map(
                              (element) =>
                                element.getAttribute("aria-label") ??
                                element.textContent ??
                                element.tagName,
                            ),
                        );
                      },
                      { threshold: 1 },
                    );
                    for (const element of elements) observer.observe(element);
                  }),
              ),
            )
            .toEqual([]);
        }
      }
    }
    await measurements(info, "landing-scene-heights", heights);
    await targets(controls);
    await targets(
      page.getByRole("button", { name: "Explore the sample", exact: true }),
    );
    await targets(page.locator(".site-header, .site-footer").getByRole("link"));
    if (viewport.width === 375) {
      for (const body of await page
        .locator(
          ".landing-description, .studio-copy, .landing-studio-feedback li",
        )
        .all())
        expect(
          await body.evaluate((element) =>
            parseFloat(getComputedStyle(element).fontSize),
          ),
        ).toBeGreaterThanOrEqual(16);
    }
    await screenshot(page, info, `compact-landing-${artifactSuffix}`);
    await verify();
    expect(
      Math.max(...heights.map((item) => item.pageHeight)),
    ).toBeLessThanOrEqual(viewport.width === 1440 ? 1200 : 2000);
  });
}

test("landing uses keyboard controls with reduced motion and allows natural growth at 200% text", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const verify = await open(page, "/", "Find your voice before interview day.");
  const sample = page.getByRole("region", {
    name: "Your practice room",
  });
  await page.getByRole("button", { name: "Explore the sample" }).focus();
  await page.keyboard.press("Enter");
  await expect(sample).toBeFocused();
  await expect(
    sample.getByRole("button", { name: "Play preview", exact: true }),
  ).toBeDisabled();
  await sample
    .getByRole("button", { name: "Situational/Ethics", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await sample.getByRole("button", { name: "Next", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(
    sample.getByRole("heading", { name: "Example response", exact: true }),
  ).toBeVisible();
  const before = await page.locator(".studio-copy").evaluate((element) => ({
    font: parseFloat(getComputedStyle(element).fontSize),
    pageHeight: document.documentElement.scrollHeight,
  }));
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  expect(
    await page
      .locator(".studio-copy")
      .evaluate((element) => parseFloat(getComputedStyle(element).fontSize)),
  ).toBeGreaterThanOrEqual(before.font * 1.95);
  const measured = await layout(page, info, "landing-200-percent");
  expect(measured.pageHeight).toBeGreaterThan(before.pageHeight);
  await unclipped(
    page.locator(".landing-intro, .studio-scene, .studio-copy, .studio button"),
  );
  await targets(sample.getByRole("button"));
  await screenshot(page, info, "compact-landing-text-200-percent");
  await verify();
});

for (const viewport of [
  { width: 1280, height: 800 },
  { width: 375, height: 812 },
]) {
  test(`guided setup keeps primary actions compact and completed choices at ${viewport.width}px`, async ({
    page,
  }, info) => {
    await page.setViewportSize(viewport);
    const verify = await open(page, "/setup?demo=1", "Set up your interview");
    await expect(
      page.getByText("Synthetic interview demo", { exact: true }),
    ).toBeVisible();
    const form = page.locator(".preference-form");
    const recordPanel = async (
      panel: keyof typeof panelTitles,
      action: string,
    ) => {
      await expect(
        form.getByRole("heading", { name: panelTitles[panel], exact: true }),
      ).toBeVisible();
      const primary = form.getByRole("button", { name: action, exact: true });
      const position = await primary.evaluate((element) => {
        const box = element.getBoundingClientRect();
        return { top: box.top + scrollY, bottom: box.bottom + scrollY };
      });
      await measurements(info, `${panel}-primary-position`, position);
      expect(position.bottom).toBeLessThanOrEqual(
        viewport.height * (viewport.width === 375 ? 1.5 : 1),
      );
      await page.evaluate(() => scrollTo(0, 0));
      if (viewport.width === 1280)
        await expect(primary).toBeInViewport({ ratio: 1 });
      await targets(form.locator("button, select"));
      for (const control of await form.getByRole("radio").all())
        await targets(control.locator(".."));
      await unclipped(form.locator(".preference-fields, label, button"));
      await layout(page, info, `${panel}-${viewport.width}`);
      await screenshot(
        page,
        info,
        `compact-setup-${panel.toLowerCase()}-${viewport.width}`,
      );
    };
    await page.getByRole("radio", { name: "IMG", exact: true }).check();
    await page
      .getByRole("combobox", { name: "Program type", exact: true })
      .selectOption("community");
    await recordPanel("Background", "Continue to format");
    await page.getByRole("button", { name: "Continue to format" }).click();
    await page.getByRole("radio", { name: "30 minutes", exact: true }).check();
    await page
      .getByRole("checkbox", { name: "Behavioral", exact: true })
      .uncheck();
    await recordPanel("Format", "Continue to device check");
    await page.getByRole("button", { name: "Add optional details" }).click();
    await page
      .getByRole("combobox", {
        name: "Interview confidence (optional)",
        exact: true,
      })
      .selectOption("4");
    await recordPanel("Personalise", "Continue to documents");
    const summary = page.getByRole("complementary", {
      name: "Your session summary",
    });
    if (viewport.width === 375) {
      const disclosure = summary.getByRole("button", {
        name: "Show session details",
      });
      await expect(disclosure).toHaveAttribute("aria-expanded", "false");
      await expect(
        summary.getByText("Interview styles", { exact: true }),
      ).toBeHidden();
      await disclosure.focus();
      await page.keyboard.press("Enter");
      await expect(
        summary.getByRole("button", { name: "Hide session details" }),
      ).toHaveAttribute("aria-expanded", "true");
      await expect(
        summary.getByText("Interview styles", { exact: true }),
      ).toBeVisible();
      for (const body of await page
        .locator(
          ".page-intro, .preference-heading p, .preference-form select, .session-summary dd",
        )
        .all())
        expect(
          await body.evaluate((element) =>
            parseFloat(getComputedStyle(element).fontSize),
          ),
        ).toBeGreaterThanOrEqual(16);
      await targets(summary.getByRole("button"));
      await unclipped(summary.locator("dl, dd, button"));
      await screenshot(page, info, "compact-mobile-expanded-summary");
    }
    await expect(summary).toContainText("30");
    await expect(summary).toContainText("4 of 5");
    await expect(summary).not.toContainText("Behavioral");
    await page
      .getByRole("button", { name: "Edit background", exact: true })
      .click();
    await expect(
      page.getByRole("radio", { name: "IMG", exact: true }),
    ).toBeChecked();
    await expect(
      page.getByRole("combobox", { name: "Program type", exact: true }),
    ).toHaveValue("community");
    await page.getByRole("button", { name: "Continue to format" }).click();
    await expect(
      page.getByRole("radio", { name: "30 minutes", exact: true }),
    ).toBeChecked();
    await expect(
      page.getByRole("checkbox", { name: "Behavioral", exact: true }),
    ).not.toBeChecked();
    await page.getByRole("button", { name: "Add optional details" }).click();
    await expect(
      page.getByRole("combobox", {
        name: "Interview confidence (optional)",
        exact: true,
      }),
    ).toHaveValue("4");
    await page
      .getByRole("button", { name: "Edit format", exact: true })
      .click();
    for (const style of styles)
      await page.getByRole("checkbox", { name: style, exact: true }).uncheck();
    await page.getByRole("button", { name: "Add optional details" }).click();
    await expect(page.getByRole("alert")).toHaveText(
      "Choose at least one interview style.",
    );
    await expect(
      form.getByRole("heading", { name: panelTitles.Format, exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("checkbox", { name: "Traditional", exact: true }),
    ).toBeFocused();
    await expect(
      page.getByRole("button", { name: "Continue to documents" }),
    ).toHaveCount(0);
    await verify();
  });
}

test("the session preview follows selections immediately and omits unanswered confidence", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  const verify = await open(page, "/setup?demo=1", "Set up your interview");
  const summary = page.getByRole("complementary", {
    name: "Your session summary",
  });
  await expect(
    summary.getByRole("heading", {
      name: "Your practice session",
      exact: true,
    }),
  ).toBeVisible();
  await expect(summary.locator(".summary-brief")).toContainText("15");
  await expect(summary.getByText("Confidence", { exact: true })).toHaveCount(0);
  await expect(summary).not.toContainText("Not answered");
  const selectedStyles = summary.getByRole("list").getByRole("listitem");
  await expect(selectedStyles).toHaveText([
    "✓ Traditional",
    "✓ Behavioral",
    "✓ Situational/Ethics",
  ]);
  for (const chip of await selectedStyles.all())
    await expect(chip).toBeVisible();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("radio", { name: "30 minutes", exact: true }).check();
  await expect(summary.locator(".summary-brief")).toContainText("30");
  await page
    .getByRole("checkbox", { name: "Behavioral", exact: true })
    .uncheck();
  await expect(selectedStyles).toHaveText([
    "✓ Traditional",
    "✓ Situational/Ethics",
  ]);
  await expect(summary).not.toContainText("Behavioral");
  for (const chip of await selectedStyles.all())
    await expect(chip).toBeVisible();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await expect(
    summary.getByText("Specialty-level practice", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("checkbox", { name: "Tailor to a specific program" })
    .check();
  await expect(
    summary.getByText("Your supplied program facts", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("checkbox", { name: "Tailor to a specific program" })
    .uncheck();
  await expect(
    summary.getByText("Specialty-level practice", { exact: true }),
  ).toBeVisible();
  const confidence = page.getByRole("combobox", {
    name: "Interview confidence (optional)",
    exact: true,
  });
  await confidence.selectOption("4");
  await expect(summary.getByText("Confidence", { exact: true })).toBeVisible();
  await expect(summary.getByText("4 of 5", { exact: true })).toBeVisible();
  await screenshot(page, info, "compact-session-preview-selected");
  await confidence.selectOption("");
  await expect(summary.getByText("Confidence", { exact: true })).toHaveCount(0);
  await expect(summary.getByText("4 of 5", { exact: true })).toHaveCount(0);
  await expect(summary).not.toContainText("Not answered");
  await verify();
});

test("setup at 200% text grows naturally and keeps optional program fields readable", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const verify = await open(page, "/setup?demo=1", "Set up your interview");
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await page
    .getByRole("checkbox", { name: "Tailor to a specific program" })
    .check();
  const program = page.getByRole("textbox", {
    name: "Program name",
    exact: true,
  });
  await program.fill("Fictional Teaching Program");
  const before = await program.evaluate((element) => ({
    font: parseFloat(getComputedStyle(element).fontSize),
    pageHeight: document.documentElement.scrollHeight,
  }));
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  expect(
    await program.evaluate((element) =>
      parseFloat(getComputedStyle(element).fontSize),
    ),
  ).toBeGreaterThanOrEqual(before.font * 1.95);
  const measured = await layout(page, info, "setup-200-percent");
  expect(measured.pageHeight).toBeGreaterThan(before.pageHeight);
  const progressLabels = page.locator(
    ".journey-progress li, .preference-tabs button, .preference-tab-label",
  );
  const labelMeasurements = await progressLabels.evaluateAll((labels) =>
    labels.map((label) => {
      const words: { word: string; lines: number }[] = [];
      const nodes = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
      while (nodes.nextNode()) {
        const node = nodes.currentNode;
        for (const match of node.textContent!.matchAll(/[A-Za-z]+/g)) {
          const range = document.createRange();
          range.setStart(node, match.index);
          range.setEnd(node, match.index + match[0].length);
          words.push({ word: match[0], lines: range.getClientRects().length });
        }
      }
      const box = label.getBoundingClientRect();
      return {
        label: label.textContent,
        top: box.top + scrollY,
        left: box.left,
        width: box.width,
        section: label.closest("ol")?.getAttribute("aria-label"),
        words,
      };
    }),
  );
  await measurements(
    info,
    "setup-200-percent-progress-labels",
    labelMeasurements,
  );
  expect(
    labelMeasurements
      .flatMap((label) => label.words)
      .filter((word) => word.lines !== 1),
  ).toEqual([]);
  const stages = labelMeasurements.filter(
    (label) => label.section === "Interview setup progress",
  );
  expect(stages.map((label) => label.label)).toEqual([
    "1Setup",
    "2Device check",
    "3Interview",
  ]);
  for (const [index, label] of stages.entries()) {
    const next = stages[index + 1];
    if (next && label.top === next.top)
      expect(label.left + label.width).toBeLessThanOrEqual(next.left + 1);
  }
  const preferences = labelMeasurements.filter(
    (label) => label.section === "Preference sections",
  );
  expect(new Set(preferences.map((label) => label.top)).size).toBeGreaterThan(
    1,
  );
  await unclipped(progressLabels);
  await unclipped(
    page.locator(
      ".preference-fields, .preference-form label, .preference-form button, .preference-heading p",
    ),
  );
  await targets(
    page.locator(".preference-form button, .preference-form select"),
  );
  await expect(program).toHaveValue("Fictional Teaching Program");
  await screenshot(page, info, "compact-setup-text-200-percent");
  await verify();
});

test("static setup keeps future specialties behind an accessible disclosure and disabled", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const verify = await open(page, "/setup?mock=1", "Set up your interview");
  const disclosure = page
    .locator("summary")
    .filter({ hasText: /^More specialties \(coming soon\)$/ });
  const family = page.getByRole("radio", {
    name: "Family Medicine",
    exact: true,
    includeHidden: true,
  });
  await expect(disclosure).toBeVisible();
  await expect(family).toBeHidden();
  await targets(disclosure);
  await disclosure.focus();
  await page.keyboard.press("Enter");
  for (const name of [
    "Family Medicine",
    "Pediatrics",
    "Pediatric Neurology (Child Neurology)",
    "Psychiatry",
    "Physical Medicine and Rehabilitation (PM&R)",
  ]) {
    const specialty = page.getByRole("radio", { name, exact: true });
    await expect(specialty).toBeDisabled();
    await expect(specialty.locator("..")).toBeVisible();
  }
  await expect(
    page.getByRole("radio", { name: "Internal Medicine", exact: true }),
  ).toBeChecked();
  await expect(
    page.getByRole("button", { name: "Start interview", exact: true }),
  ).toHaveCount(0);
  await layout(page, info, "static-future-specialties");
  await screenshot(page, info, "compact-static-specialties-expanded");
  await verify();
});
