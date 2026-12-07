import { expect, test, type Page } from "@playwright/test";

import type { PublicConfig } from "../../src/config/client";
import { useStaticGraphics } from "./graphics";

const configuration: PublicConfig = {
  appName: "ShortCoat",
  personaName: "Dr. Morgan",
  specialties: [
    { id: "internal-medicine", name: "Internal Medicine", status: "active" },
    { id: "general-surgery", name: "General Surgery", status: "coming_soon" },
    { id: "family-medicine", name: "Family Medicine", status: "coming_soon" },
    { id: "pediatrics", name: "Pediatrics", status: "coming_soon" },
    {
      id: "pediatric-neurology",
      name: "Pediatric Neurology (Child Neurology)",
      status: "coming_soon",
    },
    { id: "psychiatry", name: "Psychiatry", status: "coming_soon" },
    { id: "pmr", name: "PM&R", status: "coming_soon" },
  ],
  styles: [
    { id: "traditional", name: "Traditional" },
    { id: "behavioral", name: "Behavioral" },
    { id: "situational_ethics", name: "Situational/Ethics" },
  ],
  targetMinutesOptions: [15, 30],
  features: {
    // Since #114 the production app sends a signed-out visitor from /setup to
    // sign-in; the local, start-nothing setup preview is the mock-mode page.
    mockMode: true,
    eyeTrackingEnabled: false,
    showDomainScores: false,
    showWeightedAverage: false,
    showGlobalRating: false,
  },
};

async function openSetup(page: Page) {
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 401,
      json: { code: "unauthorized", message: "Sign in is required." },
    }),
  );
  await page.route("**/api/config", (route) =>
    route.fulfill({ json: configuration }),
  );
  const sessionCheck = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/auth/me" &&
      response.request().method() === "GET",
  );
  await page.goto("/setup");
  await sessionCheck;
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
}

test("native controls support keyboard selection, visible focus and validation recovery", async ({
  page,
}) => {
  await openSetup(page);
  const medicine = page.getByRole("radio", {
    name: "Internal Medicine",
    exact: true,
  });
  const surgery = page.getByRole("radio", {
    name: "General Surgery",
    exact: true,
  });
  await medicine.focus();
  await page.keyboard.press("ArrowRight");
  await expect(surgery).toBeChecked();
  await expect(surgery).toBeFocused();
  const focusedChoice = surgery.locator("..");
  expect(
    await focusedChoice.evaluate((element) => {
      const style = getComputedStyle(element);
      return (
        style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2
      );
    }),
  ).toBe(true);

  await page.getByRole("button", { name: "Continue to format" }).click();
  const traditional = page.getByRole("checkbox", { name: "Traditional" });
  await traditional.focus();
  await expect(traditional).toBeFocused();
  await page.keyboard.press("Space");
  await expect(traditional).not.toBeChecked();
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("checkbox", { name: "Behavioral" }),
  ).toBeFocused();
  await page.keyboard.press("Space");
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("checkbox", { name: "Situational/Ethics" }),
  ).toBeFocused();
  await page.keyboard.press("Space");
  await page.getByRole("button", { name: "Continue to personalise" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toHaveText(
    "Choose at least one interview style.",
  );
  await expect(traditional).toBeFocused();
  await page.keyboard.press("Space");
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Continue to personalise" }).click();
  await page.getByRole("button", { name: "Preview my setup" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main").getByRole("status")).toContainText(
    "Your setup preview is ready.",
  );
  await expect(
    page.getByRole("heading", { name: "Your setup", exact: true }),
  ).toBeFocused();
});

test("unavailable specialties stay visible and disabled while synthetic Surgery remains isolated", async ({
  page,
}) => {
  await openSetup(page);
  await expect(
    page.getByRole("radio", { name: /Family Medicine/ }),
  ).toHaveCount(0);
  await page
    .getByText("More specialties (coming soon)", { exact: true })
    .click();
  for (const name of [
    /Family Medicine/,
    /^Pediatrics/,
    /Pediatric Neurology/,
    /Psychiatry/,
    /PM&R/,
  ]) {
    const control = page.getByRole("radio", { name });
    await expect(control).toBeDisabled();
    await expect(control.locator("..")).toBeVisible();
    await expect(control.locator("..")).toContainText("Coming soon");
  }
  await expect(
    page.getByRole("radio", { name: "Internal Medicine", exact: true }),
  ).toBeChecked();
  await page
    .getByRole("radio", { name: "General Surgery", exact: true })
    .check();
  await expect(page.locator(".setup-summary")).toContainText("General Surgery");
  expect(configuration.specialties[1].status).toBe("coming_soon");
  await expect(
    page.getByRole("button", {
      name: /Join with microphone|Join by typing|Start interview/i,
    }),
  ).toHaveCount(0);
});

for (const viewport of [
  { name: "desktop", width: 1440, height: 900 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "phone", width: 390, height: 844 },
]) {
  test(`local changes and submit make no content request, storage write or media request on ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({
      width: viewport.width,
      height: viewport.height,
    });
    // This privacy test does not assert 3D rendering; see graphics.ts.
    await useStaticGraphics(page);
    await openSetup(page);
    // Finish the optional first-party graphics bootstrap before measuring interactions.
    const presence = page.locator(".setup-summary .voice-presence");
    await presence.scrollIntoViewIfNeeded();
    await expect(presence).toHaveAttribute("data-renderer", /ready|fallback/);
    const requests: string[] = [];
    page.on("request", (request) => requests.push(request.url()));
    await page.evaluate(() => {
      const probe = { operations: [] as string[] };
      Object.defineProperty(window, "setupPrivacyProbe", { value: probe });
      const blocked = (operation: string): never => {
        probe.operations.push(operation);
        throw new Error("Synthetic setup boundary violation.");
      };
      Storage.prototype.setItem = () => blocked("storage");
      IDBFactory.prototype.open = () => blocked("indexeddb");
      window.fetch = () => blocked("fetch");
      XMLHttpRequest.prototype.send = () => blocked("xhr");
      Object.defineProperty(navigator, "sendBeacon", {
        value: () => blocked("beacon"),
      });
      navigator.mediaDevices.getUserMedia = () => blocked("media");
    });
    const initialUrl = page.url();
    await page
      .getByRole("radio", { name: "General Surgery", exact: true })
      .check();
    await page.getByRole("button", { name: "Continue to format" }).click();
    await page.getByRole("radio", { name: "30 minutes", exact: true }).check();
    await page.getByRole("button", { name: "Continue to personalise" }).click();
    const summary = page.getByRole("complementary", {
      name: "Your session summary",
    });
    const detailsToggle = summary.getByRole("button", {
      name: "Show session details",
      exact: true,
    });
    if (await detailsToggle.isVisible()) {
      await expect(detailsToggle).toHaveAttribute("aria-expanded", "false");
      await detailsToggle.click();
      await expect(
        summary.getByRole("button", {
          name: "Hide session details",
          exact: true,
        }),
      ).toHaveAttribute("aria-expanded", "true");
    }
    await expect(summary.getByText("Confidence", { exact: true })).toHaveCount(
      0,
    );
    await page.getByRole("radio", { name: "5", exact: true }).check();
    await expect(summary.getByText("5 of 5", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Leave unanswered" }).click();
    await expect(summary.getByText("Confidence", { exact: true })).toHaveCount(
      0,
    );
    await expect(summary).not.toContainText("Not answered");
    await page.getByRole("button", { name: "Preview my setup" }).click();
    await expect(page.getByRole("main").getByRole("status")).toContainText(
      "Nothing has been saved or started.",
    );
    expect(requests).toEqual([]);
    expect(page.url()).toBe(initialUrl);
    const snapshot = await page.evaluate(() => ({
      operations: (
        window as unknown as { setupPrivacyProbe: { operations: string[] } }
      ).setupPrivacyProbe.operations,
      local: { ...localStorage },
      session: { ...sessionStorage },
      cookies: document.cookie,
    }));
    expect(snapshot).toEqual({
      operations: [],
      local: {},
      session: {},
      cookies: "",
    });
    await expect(page.locator("video, audio, iframe")).toHaveCount(0);
    await page.reload();
    await expect(
      page.getByRole("radio", { name: "Internal Medicine", exact: true }),
    ).toBeChecked();
    await page.getByRole("button", { name: "Continue to format" }).click();
    await expect(
      page.getByRole("radio", { name: "15 minutes", exact: true }),
    ).toBeChecked();
    await page.getByRole("button", { name: "Continue to personalise" }).click();
    await expect(
      page.getByRole("radio", { name: "5", exact: true }),
    ).not.toBeChecked();
  });
}

for (const viewport of [
  { name: "small phone", width: 320, height: 740 },
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1440, height: 1100 },
  { name: "landscape", width: 812, height: 375 },
]) {
  test(`setup reflows without horizontal overflow on ${viewport.name}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize(viewport);
    await openSetup(page);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
    const experience = page.locator(".setup-experience");
    const bounds = await experience.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.x).toBeGreaterThanOrEqual(0);
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(viewport.width);
    if (viewport.name === "desktop" || viewport.name === "mobile") {
      await page
        .getByRole("heading", { name: "Set up your interview" })
        .scrollIntoViewIfNeeded();
      await testInfo.attach(`setup-${viewport.name}`, {
        body: await page.screenshot({
          path: testInfo.outputPath(`setup-${viewport.name}.png`),
          fullPage: true,
          animations: "disabled",
        }),
        contentType: "image/png",
      });
    }
    await page.getByRole("button", { name: "Continue to format" }).click();
    await page.getByRole("button", { name: "Continue to personalise" }).click();
    await page.getByRole("button", { name: "Preview my setup" }).click();
    await expect(
      page.getByRole("heading", { name: "Your setup", exact: true }),
    ).toBeInViewport();
  });
}

test("text at twice the default size stays readable and within the page", async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await openSetup(page);
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Continue to personalise" }).click();
  await expect(
    page.getByRole("button", { name: "Preview my setup" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  for (const label of await page.locator(".setup-choice").all()) {
    const bounds = await label.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(768);
  }
});

test("reduced motion removes entry, selection and acknowledgment animation", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openSetup(page);
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("radio", { name: "30 minutes", exact: true }).check();
  await page.getByRole("button", { name: "Continue to personalise" }).click();
  await page.getByRole("radio", { name: "4", exact: true }).check();
  await page.getByRole("button", { name: "Preview my setup" }).click();
  const moving = await page
    .locator(".setup-experience, .setup-experience *")
    .evaluateAll((elements) =>
      elements
        .filter((element) => {
          const style = getComputedStyle(element);
          return (
            style.animationName !== "none" ||
            style.transitionDuration
              .split(",")
              .some((value) => parseFloat(value) > 0)
          );
        })
        .map((element) => ({
          tag: element.tagName,
          className: element.className,
          animation: getComputedStyle(element).animationName,
          transition: getComputedStyle(element).transitionDuration,
        })),
    );
  expect(moving).toEqual([]);
});
