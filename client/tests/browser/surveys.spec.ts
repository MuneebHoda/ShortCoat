import { expect, test, type Page } from "@playwright/test";

import type { PublicConfig } from "../../src/config/client";
import { readAnalyticsType } from "./analytics";
import { useStaticGraphics } from "./graphics";

test.beforeEach(async ({ page }) => {
  await useStaticGraphics(page);
});

const reportA = "d909da34-7d21-4346-9bb1-27f85b0362cf";
const reportB = "6ed4e295-472c-46c9-91cd-53c4b6415ae1";
const nextEligibleAt = "2027-02-11T12:30:00Z";
const config: PublicConfig = {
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
type Scenario = {
  authenticated: boolean;
  canSubmit: boolean;
  nextEligibleAt: string | null;
  statusHTTP: number;
  postHTTP: number;
  postCode: string;
  statusCalls: { context: string | null; interviewId: string | null }[];
  bodies: string[];
  unexpected: string[];
};
async function installApi(page: Page, initial: Partial<Scenario> = {}) {
  const scenario: Scenario = {
    authenticated: true,
    canSubmit: true,
    nextEligibleAt: null,
    statusHTTP: 200,
    postHTTP: 200,
    postCode: "accepted",
    statusCalls: [],
    bodies: [],
    unexpected: [],
    ...initial,
  };
  await page.addInitScript(() => {
    // Fail rather than persisting any submitted feedback or identifier.
    Storage.prototype.setItem = () => {
      throw new Error("Synthetic survey browser storage boundary");
    };
  });
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/events") {
      // Validates that telemetry carries only its declared empty-props envelope.
      readAnalyticsType(request);
      return route.fulfill({ json: { schemaVersion: 1, code: "accepted" } });
    }
    if (url.pathname === "/api/config") return route.fulfill({ json: config });
    if (url.pathname === "/api/auth/me")
      return route.fulfill({
        status: scenario.authenticated ? 200 : 401,
        json: scenario.authenticated
          ? { authenticated: true, isAdmin: false }
          : { code: "unauthorized" },
      });
    // A signed-in production session reads its notice status (#114); a read only.
    if (url.pathname === "/api/privacy" && request.method() === "GET")
      return route.fulfill({
        json: { schemaVersion: 1, noticeVersion: 1, acknowledged: true },
      });
    if (url.pathname === "/api/allowance")
      return route.fulfill({
        json: {
          canStart: false,
          reason: "allowance_unavailable",
          nextFreeAt: "2027-02-18T12:30:00Z",
          hasGrant: false,
        },
      });
    if (url.pathname === "/api/survey") {
      if (request.method() === "GET") {
        scenario.statusCalls.push({
          context: url.searchParams.get("context"),
          interviewId: url.searchParams.get("interviewId"),
        });
        return route.fulfill({
          status: scenario.statusHTTP,
          json:
            scenario.statusHTTP === 200
              ? {
                  schemaVersion: 1,
                  canSubmit: scenario.canSubmit,
                  nextEligibleAt: scenario.nextEligibleAt,
                }
              : {
                  schemaVersion: 1,
                  code:
                    scenario.statusHTTP === 401
                      ? "unauthorized"
                      : "unavailable",
                  nextEligibleAt: null,
                },
        });
      }
      if (request.method() === "POST") {
        scenario.bodies.push(request.postData() ?? "");
        return route.fulfill({
          status: scenario.postHTTP,
          json: {
            schemaVersion: 1,
            code: scenario.postCode,
            nextEligibleAt: scenario.nextEligibleAt,
          },
        });
      }
    }
    scenario.unexpected.push(url.pathname);
    return route.abort("blockedbyclient");
  });
  return scenario;
}
function survey(page: Page) {
  return page.getByRole("region", { name: "Help shape future practice" });
}
async function openComingSoon(page: Page) {
  await page.goto("/coming-soon");
  await expect(
    survey(page).getByRole("button", { name: "Send feedback" }),
  ).toBeVisible();
}

test("ComingSoon submits optional feedback with native keyboard controls", async ({
  page,
}) => {
  const scenario = await installApi(page);
  await page.setViewportSize({ width: 375, height: 812 });
  await openComingSoon(page);
  const form = survey(page);
  const choices = form.getByRole("group", {
    name: "Would you pay for another practice interview?",
  });
  await choices.getByRole("radio", { name: "No answer", exact: true }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(
    choices.getByRole("radio", { name: "No", exact: true }),
  ).toBeChecked();
  await page.keyboard.press("ArrowLeft");
  await expect(
    choices.getByRole("radio", { name: "Maybe", exact: true }),
  ).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(form.getByRole("combobox")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(
    form.getByRole("button", { name: "Send feedback" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(form.getByRole("status")).toHaveText(
    "Thank you. Your feedback was received.",
  );
  await expect(form.getByRole("status")).toBeFocused();
  // Development StrictMode can replay the initial read, never the mutation.
  expect(scenario.statusCalls.length).toBeGreaterThanOrEqual(1);
  expect(scenario.statusCalls.length).toBeLessThanOrEqual(2);
  for (const call of scenario.statusCalls)
    expect(call).toEqual({ context: "coming_soon", interviewId: null });
  expect(scenario.bodies).toHaveLength(1);
  const payload = JSON.parse(scenario.bodies[0]);
  expect(payload).toEqual({
    schemaVersion: 1,
    submissionId: expect.stringMatching(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    ),
    context: "coming_soon",
    wouldPay: "maybe",
  });
  expect(scenario.unexpected).toEqual([]);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

test("ComingSoon honours the server-owned 30-day window without enabling questions", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    canSubmit: false,
    nextEligibleAt,
  });
  await page.goto("/coming-soon");
  const form = survey(page);
  await expect(
    form.getByText("Feedback is not available again yet."),
  ).toBeVisible();
  await expect(form.locator("time")).toHaveAttribute(
    "datetime",
    nextEligibleAt,
  );
  await expect(form.getByRole("radio")).toHaveCount(0);
  await expect(form.getByRole("button", { name: "Send feedback" })).toHaveCount(
    0,
  );
  expect(scenario.bodies).toHaveLength(0);
});

test("ComingSoon stays closed on a status error until a successful retry", async ({
  page,
}) => {
  const scenario = await installApi(page, { statusHTTP: 503 });
  await page.goto("/coming-soon");
  const form = survey(page);
  await expect(form.getByRole("alert")).toHaveText(/temporarily unavailable/);
  await expect(form.getByRole("radio")).toHaveCount(0);
  scenario.statusHTTP = 200;
  const initialReads = scenario.statusCalls.length;
  const retry = form.getByRole("button", { name: "Try availability again" });
  await retry.focus();
  await retry.press("Enter");
  await expect(
    form.getByRole("button", { name: "Send feedback" }),
  ).toBeVisible();
  expect(scenario.statusCalls).toHaveLength(initialReads + 1);
  expect(scenario.bodies).toHaveLength(0);
});

test("ComingSoon displays the server date after a rate-limited submission", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    postHTTP: 429,
    postCode: "rate_limited",
    nextEligibleAt,
  });
  await openComingSoon(page);
  const form = survey(page);
  await form.getByRole("radio", { name: "Maybe", exact: true }).check();
  await form.getByRole("button", { name: "Send feedback" }).press("Enter");
  await expect(form.getByRole("alert")).toHaveText(
    "Feedback is not available again yet.",
  );
  await expect(form.locator("time")).toHaveAttribute(
    "datetime",
    nextEligibleAt,
  );
  await expect(form.getByRole("combobox")).toBeDisabled();
  await expect(
    form.getByRole("button", { name: "Retry same feedback" }),
  ).toHaveCount(0);
  expect(scenario.bodies).toHaveLength(1);
});

test("ComingSoon retries identical feedback and handles an expired survey session", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    postHTTP: 503,
    postCode: "unavailable",
  });
  await openComingSoon(page);
  const form = survey(page);
  await form.getByRole("radio", { name: "Maybe", exact: true }).check();
  await form.getByRole("button", { name: "Send feedback" }).press("Enter");
  await expect(
    form.getByRole("button", { name: "Retry same feedback" }),
  ).toBeVisible();
  await expect(
    form.getByRole("radio", { name: "Yes", exact: true }),
  ).toBeDisabled();
  scenario.postHTTP = 200;
  scenario.postCode = "duplicate";
  await form
    .getByRole("button", { name: "Retry same feedback" })
    .press("Enter");
  await expect(form.getByRole("status")).toHaveText(
    "Your feedback was already received. Thank you.",
  );
  expect(scenario.bodies).toHaveLength(2);
  expect(scenario.bodies[1]).toBe(scenario.bodies[0]);
  scenario.statusHTTP = 401;
  await page.reload();
  await expect(survey(page).getByRole("alert")).toHaveText(/session has ended/);
  await expect(survey(page).getByRole("radio")).toHaveCount(0);
});

test("synthetic report completion resets the form and attempt for the next report", async ({
  page,
}) => {
  const scenario = await installApi(page, {
    postHTTP: 503,
    postCode: "unavailable",
  });
  await page.goto("/tests/browser/surveys.html");
  const form = page.getByRole("region", { name: "A moment to reflect" });
  await expect(
    form.getByRole("button", { name: "Send feedback" }),
  ).toBeVisible();
  await form
    .getByRole("group", { name: "How useful was the report?" })
    .getByRole("radio", { name: "4", exact: true })
    .check();
  await form.getByRole("radio", { name: "Maybe", exact: true }).check();
  await form.getByRole("button", { name: "Send feedback" }).press("Enter");
  await expect(
    form.getByRole("button", { name: "Retry same feedback" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Show next synthetic report" })
    .click();
  await expect(page.getByText("Synthetic report B completed.")).toBeVisible();
  await expect(
    form.getByRole("button", { name: "Send feedback" }),
  ).toBeVisible();
  await expect(
    form.getByRole("radio", { name: "Maybe", exact: true }),
  ).not.toBeChecked();
  await expect(form.getByRole("combobox")).toHaveValue("");
  await expect(
    form
      .getByRole("group", { name: "How useful was the report?" })
      .getByRole("radio", { name: "No answer", exact: true }),
  ).toBeChecked();
  scenario.postHTTP = 200;
  scenario.postCode = "accepted";
  const realism = form.getByRole("group", {
    name: "How realistic did the interview feel?",
  });
  await realism.getByRole("radio", { name: "No answer", exact: true }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(
    realism.getByRole("radio", { name: "5", exact: true }),
  ).toBeChecked();
  await form.getByRole("button", { name: "Send feedback" }).press("Enter");
  await expect(form.getByRole("status")).toHaveText(
    "Thank you. Your feedback was received.",
  );
  const first = JSON.parse(scenario.bodies[0]);
  const second = JSON.parse(scenario.bodies[1]);
  expect(first.interviewId).toBe(reportA);
  expect(second.interviewId).toBe(reportB);
  expect(second.submissionId).not.toBe(first.submissionId);
  expect(second).not.toHaveProperty("usefulness");
  expect(second).not.toHaveProperty("wouldPay");
  expect(scenario.statusCalls).toEqual([
    { context: "post_report", interviewId: reportA },
    { context: "post_report", interviewId: reportB },
  ]);
  expect(scenario.unexpected).toEqual([]);
});
