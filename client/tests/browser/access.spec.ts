import { expect, test, type Page, type TestInfo } from "@playwright/test";

import type { Allowance } from "../../src/access/api";
import type { PublicConfig } from "../../src/config/client";
import { readAnalyticsType } from "./analytics";
import { useStaticGraphics } from "./graphics";

// Access tests assert sign-in, allowance and privacy flows, never 3D
// rendering; see graphics.ts.
test.beforeEach(async ({ page }) => {
  await useStaticGraphics(page);
});

const configuration: PublicConfig = {
  appName: "ShortCoat",
  personaName: "Dr. Morgan",
  specialties: [
    { id: "internal-medicine", name: "Internal Medicine", status: "active" },
    { id: "general-surgery", name: "General Surgery", status: "coming_soon" },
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
const eligible: Allowance = {
  canStart: true,
  reason: null,
  nextFreeAt: null,
  hasGrant: false,
};
const exhausted: Allowance = {
  canStart: false,
  reason: "allowance_unavailable",
  nextFreeAt: "2026-12-05T12:00:00Z",
  hasGrant: false,
};
const syntheticEmail = "browser-private-synthetic@example.test";
const syntheticCode = "Z7XY-W5UV";
const privateDetail = "SYNTHETIC_PRIVATE_SERVER_DETAIL";

type Scenario = {
  paused?: boolean;
  authenticated: boolean;
  allowance: Allowance;
  loginStatus: number;
  logoutStatus: number;
  allowanceStatus: number;
  failLoginNetwork: boolean;
  waitLogin?: Promise<void>;
  waitAllowance?: Promise<void>;
  calls: { path: string; method: string }[];
  events: string[];
  acknowledged: boolean;
};

function gate() {
  let release!: () => void;
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

async function installApi(page: Page, initial: Partial<Scenario> = {}) {
  const scenario: Scenario = {
    authenticated: false,
    allowance: eligible,
    loginStatus: 200,
    logoutStatus: 200,
    allowanceStatus: 200,
    failLoginNetwork: false,
    calls: [],
    events: [],
    acknowledged: false,
    ...initial,
  };
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    scenario.calls.push({ path, method: request.method() });
    let status = 200;
    let json: unknown;
    if (path === "/api/events") {
      scenario.events.push(readAnalyticsType(request));
      json = { schemaVersion: 1, code: "accepted" };
    } else if (path === "/api/config") {
      if (scenario.paused)
        return route.fulfill({
          headers: { "X-ShortCoat-Interviews": "paused" },
          json: configuration,
        });
      json = configuration;
    } else if (path === "/api/auth/me") {
      status = scenario.authenticated ? 200 : 401;
      json = scenario.authenticated
        ? { authenticated: true, isAdmin: false }
        : { code: "unauthorized", message: "Sign in is required." };
    } else if (path === "/api/auth/code") {
      await scenario.waitLogin;
      if (scenario.failLoginNetwork) {
        await route.abort("failed");
        return;
      }
      status = scenario.loginStatus;
      if (status === 200) {
        scenario.authenticated = true;
        json = { authenticated: true, isAdmin: false };
      } else
        json = {
          code:
            status === 429
              ? "rate_limited"
              : status === 401
                ? "invalid_credentials"
                : "unavailable",
          message: privateDetail,
          contact: "untrusted-contact@example.test",
        };
    } else if (path === "/api/auth/logout") {
      scenario.authenticated = false;
      status = scenario.logoutStatus;
      json =
        status === 200
          ? { authenticated: false, isAdmin: false }
          : { code: "unavailable", message: privateDetail };
    } else if (path === "/api/allowance") {
      await scenario.waitAllowance;
      status = scenario.authenticated ? scenario.allowanceStatus : 401;
      json =
        status === 200
          ? scenario.allowance
          : {
              code: status === 401 ? "unauthorized" : "unavailable",
              message: privateDetail,
            };
    } else if (path === "/api/privacy") {
      status = scenario.authenticated ? 200 : 401;
      json = scenario.authenticated
        ? {
            schemaVersion: 1,
            noticeVersion: 1,
            acknowledged: scenario.acknowledged,
          }
        : { code: "unauthorized", message: "Sign in is required." };
    } else if (path === "/api/privacy/acknowledge") {
      status = scenario.authenticated ? 200 : 401;
      if (scenario.authenticated) scenario.acknowledged = true;
      json = { schemaVersion: 1, noticeVersion: 1, acknowledged: true };
    } else if (path === "/api/survey" && request.method() === "GET") {
      json = { schemaVersion: 1, canSubmit: true, nextEligibleAt: null };
    } else {
      await route.abort("blockedbyclient");
      return;
    }
    // Superseded requests may have been aborted by the real controller.
    await route.fulfill({ status, json }).catch(() => undefined);
  });
  return scenario;
}

async function openSignIn(page: Page) {
  await page.goto("/sign-in");
  await expect(
    page.getByRole("heading", { name: "Pilot sign-in." }),
  ).toBeVisible();
  await expect(page.getByLabel("Invited email", { exact: true })).toBeEnabled();
}

async function signIn(page: Page, email = syntheticEmail) {
  await page.getByLabel("Invited email", { exact: true }).fill(email);
  await page.getByLabel("Personal code", { exact: true }).fill(syntheticCode);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

test("paused students sign in, revisit and leave without starting setup or sending events", async ({
  page,
}) => {
  const state = await installApi(page, { paused: true });
  await page.setViewportSize({ width: 320, height: 700 });
  await openSignIn(page);
  const privacy = page.getByRole("link", { name: "Read the privacy notice" });
  await expect(privacy).toHaveAttribute("href", "/privacy.html");
  await signIn(page);
  const heading = page.getByRole("heading", { name: "Interviews are paused" });
  await expect(heading).toBeVisible();
  await expect(page).toHaveURL(/\/setup$/);
  await expect(
    page.getByRole("link", { name: "Back to home" }),
  ).toHaveAttribute("href", "/");
  await expect(privacy).toHaveAttribute("href", "/privacy.html");
  await expect(page.getByRole("form")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /start|setup|documents/i }),
  ).toHaveCount(0);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  await page.reload();
  await expect(heading).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  await expect(page.getByText("You’re signed out.")).toBeVisible();
  expect(new Set(state.calls.map(({ path }) => path))).toEqual(
    new Set([
      "/api/config",
      "/api/auth/me",
      "/api/auth/code",
      "/api/auth/logout",
    ]),
  );
});

const noticeTitle = "Before you start: how ShortCoat handles your information";

/** Sign-in lands on the approved notice; nothing is accepted on the student's behalf. */
async function expectNotice(page: Page, scenario: Scenario) {
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(page.getByRole("heading", { name: noticeTitle })).toBeVisible();
  await expect(
    page.getByRole("checkbox", {
      name: "I understand how ShortCoat handles my information.",
    }),
  ).not.toBeChecked();
  await expect(
    page.getByRole("button", { name: "Continue to setup" }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: /start interview/i }),
  ).toHaveCount(0);
  expect(
    scenario.calls.some((call) => call.path === "/api/privacy/acknowledge"),
  ).toBe(false);
}

/** Signed out, setup is behind sign-in; signing in again starts from fresh choices. */
async function reopenSetup(page: Page) {
  await page.getByRole("link", { name: "Practice setup", exact: true }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  await signIn(page);
  await page.getByRole("button", { name: /Continue to setup/ }).click();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await expect(page.getByLabel("Interview confidence (optional)")).toHaveValue(
    "",
  );
}

function expectNoStart(scenario: Scenario) {
  expect(
    scenario.calls.some(
      ({ path, method }) =>
        path !== "/api/events" &&
        !(path === "/api/survey" && method === "GET") &&
        // Reading the acknowledgement status is allowed; saving one is not.
        !(path === "/api/privacy" && method === "GET") &&
        /interview\/start|privacy|acknowledge|consent|events|survey/.test(path),
    ),
  ).toBe(false);
}

async function capture(page: Page, testInfo: TestInfo, name: string) {
  await expect(page.locator(".access-page")).toHaveCSS("opacity", "1");
  for (const feedback of await page.locator(".access-error").all())
    await expect(feedback).toHaveCSS("opacity", "1");
  for (const field of await page
    .locator('input[type="email"], input[name="code"]')
    .all())
    await expect(field).toHaveValue("");
  await testInfo.attach(name, {
    body: await page.screenshot({
      path: testInfo.outputPath(`${name}.png`),
      fullPage: true,
      animations: "disabled",
    }),
    contentType: "image/png",
  });
}

test("landing explains invited practice and accurate AI limits without fabricated proof", async ({
  page,
}) => {
  const scenario = await installApi(page);
  await page.goto("/");
  await expect(
    page.getByRole("heading", {
      name: "Find your voice before interview day.",
    }),
  ).toBeVisible();
  await expect(page.getByText(/Dr. Morgan, an AI interviewer/)).toBeVisible();
  await expect(
    page.getByText(
      /AI-generated feedback supports reflection and can be imperfect/,
    ),
  ).toBeVisible();
  await expect(page.getByText(/Pilot access is by invitation/)).toBeVisible();
  await page.getByRole("link", { name: "Pilot sign-in" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  expectNoStart(scenario);
});

test("navigation sends only content-free milestones and setup stays behind sign-in", async ({
  page,
}) => {
  const scenario = await installApi(page);
  const analyticsBodies: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/events")
      analyticsBodies.push(request.postData() ?? "");
  });
  // Signed out, setup sends the visitor to sign-in.
  await page.goto("/setup");
  await expect(page).toHaveURL(/\/sign-in$/);
  await expect(page.getByLabel("Invited email", { exact: true })).toBeEnabled();
  await expect.poll(() => scenario.events).toEqual(["visit"]);
  await signIn(page);
  await expectNotice(page, scenario);
  await expect.poll(() => scenario.events).toEqual(["visit", "visit"]);
  await page.getByRole("link", { name: "Coming soon", exact: true }).click();
  await expect
    .poll(() => scenario.events)
    .toEqual(["visit", "visit", "coming_soon_viewed"]);
  for (const marker of [syntheticEmail, syntheticCode, privateDetail])
    expect(analyticsBodies.join(" ")).not.toContain(marker);
  expectNoStart(scenario);
});

test("native sign-in controls provide keyboard validation, paste and cleared pending credentials", async ({
  page,
}) => {
  const login = gate();
  const scenario = await installApi(page, { waitLogin: login.promise });
  try {
    await openSignIn(page);
    const email = page.getByLabel("Invited email", { exact: true });
    const code = page.getByLabel("Personal code", { exact: true });
    await page.getByRole("button", { name: "Sign in", exact: true }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert")).toBeFocused();
    await page.getByRole("link", { name: "Enter your invited email." }).click();
    await expect(email).toBeFocused();
    expect(
      await email.evaluate((element) => getComputedStyle(element).outlineStyle),
    ).not.toBe("none");
    await page.keyboard.insertText(syntheticEmail);
    await page.keyboard.press("Tab");
    await expect(code).toBeFocused();
    expect(
      await code.evaluate((element) =>
        element.dispatchEvent(
          new ClipboardEvent("paste", { bubbles: true, cancelable: true }),
        ),
      ),
    ).toBe(true);
    await page.keyboard.insertText(syntheticCode);
    await expect(code).toHaveAttribute("type", "password");
    await expect(email).toHaveAttribute("autocomplete", "username");
    await expect(code).toHaveAttribute("autocomplete", "current-password");
    await page.getByRole("button", { name: "Show code" }).click();
    await expect(code).toHaveAttribute("type", "text");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByText("Checking your invitation…")).toBeVisible();
    await expect(email).toHaveValue("");
    await expect(code).toHaveValue("");
    await expect(code).toHaveAttribute("type", "password");
    login.release();
    await expectNotice(page, scenario);
    expectNoStart(scenario);
  } finally {
    login.release();
  }
});

test("invalid and uninvited credentials receive the same generic help without raw server details", async ({
  page,
}) => {
  const scenario = await installApi(page, { loginStatus: 401 });
  await openSignIn(page);
  for (const email of [syntheticEmail, "other-synthetic@example.test"]) {
    await signIn(page, email);
    await expect(page.getByRole("alert")).toContainText(
      "That email and code don't match an invited account.",
    );
    await expect(page.getByRole("alert")).toBeFocused();
    await expect(
      page
        .getByRole("alert")
        .getByRole("link", { name: "mtnasim@illinois.edu" }),
    ).toHaveAttribute("href", "mailto:mtnasim@illinois.edu");
    await expect(page.getByLabel("Invited email", { exact: true })).toHaveValue(
      "",
    );
    await expect(page.getByLabel("Personal code", { exact: true })).toHaveValue(
      "",
    );
    await expect(page.locator("body")).not.toContainText(privateDetail);
    await expect(page.locator("body")).not.toContainText(email);
    await expect(page.locator("body")).not.toContainText("untrusted-contact");
  }
  expectNoStart(scenario);
});

test("rate limits show feedback without inventing a reset countdown", async ({
  page,
}) => {
  await installApi(page, { loginStatus: 429 });
  await openSignIn(page);
  await signIn(page);
  await expect(page.getByRole("alert")).toContainText(
    "Too many sign-in attempts. Please try again later.",
  );
  await expect(page.getByRole("timer")).toHaveCount(0);
  await expect(page.getByRole("alert")).not.toContainText(
    /\d+\s*(?:seconds|minutes)/i,
  );
});

for (const failure of ["network", "outage"] as const) {
  test(`sign-in ${failure} remains recoverable and content-free`, async ({
    page,
  }) => {
    const scenario = await installApi(
      page,
      failure === "network" ? { failLoginNetwork: true } : { loginStatus: 503 },
    );
    await openSignIn(page);
    await signIn(page);
    await expect(page.getByRole("alert")).toContainText(
      failure === "network"
        ? "We couldn’t complete sign-in."
        : "Pilot sign-in is temporarily unavailable.",
    );
    await expect(page.locator("body")).not.toContainText(privateDetail);
    scenario.failLoginNetwork = false;
    scenario.loginStatus = 200;
    await signIn(page);
    await expectNotice(page, scenario);
    expectNoStart(scenario);
  });
}

test("eligible and grant-funded accounts stop at the privacy notice", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    allowance: {
      ...eligible,
      nextFreeAt: exhausted.nextFreeAt,
      hasGrant: true,
    },
  });
  await openSignIn(page);
  await signIn(page);
  await expectNotice(page, scenario);
  await expect(
    page.getByRole("heading", {
      name: "An interview is available on your account.",
    }),
  ).toBeVisible();
  expectNoStart(scenario);
});

for (const reason of ["capacity_unavailable", "active_interview"] as const) {
  test(`${reason} is never presented as consumed allowance`, async ({
    page,
  }) => {
    const scenario = await installApi(page, {
      allowance: { ...eligible, canStart: false, reason },
    });
    await openSignIn(page);
    await signIn(page);
    await expectNotice(page, scenario);
    await expect(
      page.getByRole("heading", {
        name:
          reason === "capacity_unavailable"
            ? "All interviewers are busy, please try again in a few minutes."
            : "An interview is already active or preparing.",
      }),
    ).toBeVisible();
    await expect(
      page.getByText("Your account has no available interview right now."),
    ).toHaveCount(0);
    scenario.allowance = eligible;
    await page.getByRole("button", { name: "Refresh allowance" }).click();
    await expect(
      page.getByRole("heading", {
        name: "An interview is available on your account.",
      }),
    ).toBeVisible();
    expectNoStart(scenario);
  });
}

test("server-exhausted allowance routes to Coming Soon with optional feedback", async ({
  page,
}) => {
  const scenario = await installApi(page, { allowance: exhausted });
  await openSignIn(page);
  await signIn(page);
  await expect(page).toHaveURL(/\/coming-soon$/);
  await expect(
    page.getByRole("heading", { name: "Paid plans are coming soon." }),
  ).toBeVisible();
  await expect(
    page.getByText(/If you are part of pilot testing/),
  ).toBeVisible();
  await expect(page.locator("time")).toHaveAttribute(
    "datetime",
    exhausted.nextFreeAt!,
  );
  await expect(
    page.getByRole("button", { name: "Send feedback" }),
  ).toBeVisible();
  await expect(page.locator("textarea, input[type=text]")).toHaveCount(0);
  await expect(page.getByRole("radio")).toHaveCount(4);
  expectNoStart(scenario);
});

test("allowance read failures do not claim a used interview and allow retry", async ({
  page,
}) => {
  const scenario = await installApi(page, { allowanceStatus: 503 });
  await openSignIn(page);
  await signIn(page);
  await expectNotice(page, scenario);
  await expect(
    page.getByRole("heading", { name: "Allowance status unavailable" }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toContainText(
    "This does not mean an interview was used.",
  );
  scenario.allowanceStatus = 200;
  await page.getByRole("button", { name: "Try allowance again" }).click();
  await expect(
    page.getByRole("heading", {
      name: "An interview is available on your account.",
    }),
  ).toBeVisible();
  expectNoStart(scenario);
});

test("logout clears local choices, and a failed revocation stays explicitly unconfirmed", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    authenticated: true,
    acknowledged: true,
    logoutStatus: 503,
  });
  await page.goto("/setup");
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await page.getByLabel("Interview confidence (optional)").selectOption("5");
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(
    page.getByText(/server sign-out could not be confirmed/),
  ).toBeVisible();
  await expect(page.getByLabel("Invited email", { exact: true })).toHaveValue(
    "",
  );
  await expect(page.getByLabel("Personal code", { exact: true })).toHaveValue(
    "",
  );
  scenario.logoutStatus = 200;
  await page.getByRole("button", { name: /retry sign.out|sign out/i }).click();
  await expect(page.getByText(/You’re signed out/)).toBeVisible();
  expect(
    scenario.calls.filter(({ path }) => path === "/api/auth/logout"),
  ).toHaveLength(2);
  await reopenSetup(page);
  expectNoStart(scenario);
});

test("server expiry on focus clears the prior in-memory setup", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    authenticated: true,
    acknowledged: true,
  });
  await page.goto("/setup");
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await page.getByLabel("Interview confidence (optional)").selectOption("4");
  scenario.authenticated = false;
  const previous = scenario.calls.filter(
    ({ path }) => path === "/api/auth/me",
  ).length;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect
    .poll(
      () => scenario.calls.filter(({ path }) => path === "/api/auth/me").length,
    )
    .toBeGreaterThan(previous);
  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByText(/Your session has expired or is no longer available/),
  ).toBeVisible();
  await expect(page.getByLabel("Invited email", { exact: true })).toHaveValue(
    "",
  );
  await reopenSetup(page);
  expectNoStart(scenario);
});

test("a late allowance response cannot restore a signed-out session", async ({
  page,
}) => {
  const allowance = gate();
  const scenario = await installApi(page, { waitAllowance: allowance.promise });
  try {
    await openSignIn(page);
    await signIn(page);
    await expect
      .poll(() => scenario.calls.some(({ path }) => path === "/api/allowance"))
      .toBe(true);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByText(/You’re signed out/)).toBeVisible();
    allowance.release();
    await expect(page).toHaveURL(/\/sign-in$/);
    await expect(
      page.getByRole("button", { name: "Sign out", exact: true }),
    ).toHaveCount(0);
    await expect(page.getByLabel("Personal code", { exact: true })).toHaveValue(
      "",
    );
    expectNoStart(scenario);
  } finally {
    allowance.release();
  }
});

test("a late successful sign-in is followed by logout before any allowance or route access", async ({
  page,
}) => {
  const login = gate();
  const scenario = await installApi(page, { waitLogin: login.promise });
  try {
    await openSignIn(page);
    await signIn(page);
    await expect(page.getByText("Checking your invitation…")).toBeVisible();
    await page
      .getByRole("button", { name: "Cancel sign-in", exact: true })
      .click();
    await expect(page.getByLabel("Invited email", { exact: true })).toHaveValue(
      "",
    );
    login.release();
    await expect(page.getByText(/You’re signed out/)).toBeVisible();
    expect(
      scenario.calls.filter(({ path }) => path === "/api/auth/logout"),
    ).toHaveLength(1);
    expect(
      scenario.calls.filter(({ path }) => path === "/api/allowance"),
    ).toHaveLength(0);
    expectNoStart(scenario);
  } finally {
    login.release();
  }
});

test("credentials never enter browser storage, logs, URLs, analytics or media", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const probe = { operations: [] as string[], logs: [] as string[] };
    Object.defineProperty(window, "accessPrivacyProbe", { value: probe });
    const blocked = (operation: string): never => {
      probe.operations.push(operation);
      throw new Error("Synthetic access privacy boundary.");
    };
    Storage.prototype.setItem = () => blocked("storage");
    IDBFactory.prototype.open = () => blocked("indexeddb");
    if (typeof CacheStorage !== "undefined")
      CacheStorage.prototype.open = () => blocked("cache");
    Object.defineProperty(navigator, "sendBeacon", {
      value: () => blocked("beacon"),
    });
    if (navigator.serviceWorker)
      navigator.serviceWorker.register = () => blocked("service-worker");
    navigator.mediaDevices.getUserMedia = () => blocked("media");
    for (const method of ["log", "warn", "error", "info", "debug"] as const)
      console[method] = (...values: unknown[]) =>
        probe.logs.push(
          values
            .map((value) => {
              try {
                return typeof value === "string"
                  ? value
                  : JSON.stringify(value);
              } catch {
                return "[unserializable]";
              }
            })
            .join(" "),
        );
  });
  const scenario = await installApi(page);
  const urls: string[] = [];
  page.on("request", (request) => urls.push(request.url()));
  await openSignIn(page);
  await signIn(page);
  await expectNotice(page, scenario);
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByText(/You’re signed out/)).toBeVisible();
  const snapshot = await page.evaluate(() => {
    const probe = (
      window as unknown as {
        accessPrivacyProbe: { operations: string[]; logs: string[] };
      }
    ).accessPrivacyProbe;
    return {
      ...probe,
      local: { ...localStorage },
      session: { ...sessionStorage },
      cookie: document.cookie,
    };
  });
  expect(snapshot.operations).toEqual([]);
  expect(snapshot.local).toEqual({});
  expect(snapshot.session).toEqual({});
  for (const marker of [syntheticEmail, syntheticCode, privateDetail]) {
    expect(JSON.stringify(snapshot)).not.toContain(marker);
    expect(urls.join(" ")).not.toContain(marker);
    expect(page.url()).not.toContain(marker);
  }
  expectNoStart(scenario);
});

for (const viewport of [
  { name: "small-phone", width: 320, height: 740 },
  { name: "mobile", width: 375, height: 812 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "desktop", width: 1440, height: 1100 },
]) {
  test(`access pages reflow without overflow on ${viewport.name}`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize(viewport);
    const scenario = await installApi(page);
    for (const entry of [
      {
        path: "/",
        name: "landing",
        title: "Find your voice before interview day.",
      },
      {
        path: "/sign-in",
        name: "sign-in",
        title: "Pilot sign-in.",
      },
      {
        path: "/privacy",
        name: "privacy-notice",
        title: noticeTitle,
      },
      {
        path: "/coming-soon",
        name: "allowance-used",
        title: "Paid plans are coming soon.",
      },
    ]) {
      scenario.authenticated =
        entry.name === "privacy-notice" || entry.name === "allowance-used";
      scenario.allowance =
        entry.name === "allowance-used" ? exhausted : eligible;
      await page.goto(entry.path);
      await expect(
        page.getByRole("heading", { name: entry.title }),
      ).toBeVisible();
      if (entry.name === "sign-in")
        await expect(
          page.getByLabel("Invited email", { exact: true }),
        ).toBeEnabled();
      if (entry.name === "privacy-notice")
        await expect(
          page.getByRole("heading", {
            name: "An interview is available on your account.",
          }),
        ).toBeVisible();
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      ).toBe(true);
      if (viewport.name === "desktop" || viewport.name === "mobile")
        await capture(page, testInfo, `access-${entry.name}-${viewport.name}`);
    }
    expectNoStart(scenario);
  });
}

test("busy and unavailable allowance screenshots show distinct non-consumption states", async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 1100 });
  const scenario = await installApi(page, {
    authenticated: true,
    allowance: { ...eligible, canStart: false, reason: "capacity_unavailable" },
  });
  await page.goto("/privacy");
  await expect(
    page.getByRole("heading", {
      name: "All interviewers are busy, please try again in a few minutes.",
    }),
  ).toBeVisible();
  await capture(page, testInfo, "access-allowance-busy-desktop");
  scenario.allowanceStatus = 503;
  await page.getByRole("button", { name: "Refresh allowance" }).click();
  await expect(
    page.getByRole("heading", { name: "Allowance status unavailable" }),
  ).toBeVisible();
  await capture(page, testInfo, "access-allowance-failure-desktop");
});

test("enlarged text and reduced motion preserve functional access pages", async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await installApi(page);
  await openSignIn(page);
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("alert")).toBeFocused();
  const moving = await page
    .locator(".access-page, .access-page *")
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
        .map((element) => ({ tag: element.tagName, class: element.className })),
    );
  expect(moving).toEqual([]);
});
