import { readFile } from "node:fs/promises";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";
import {
  expect,
  test as base,
  type BrowserContext,
  type Page,
} from "@playwright/test";

import {
  ORIGIN,
  SyntheticApi,
  eligible,
  exhausted,
  type SyntheticUser,
} from "../fixtures/e2e-api";
import { expectNamedControls, expectReadable } from "./accessibility";
import { useStaticGraphics } from "./graphics";
import type {} from "./e2e-harness";
import { syntheticReview } from "../fixtures/setup";

/*
 * Issue #47: the integrated student journey through real application
 * components. The browser runs the actual App, controllers, HTTP clients,
 * microphone controller and report/PDF worker; only the web API (SyntheticApi)
 * and the LiveKit room with its agent (ScriptedRoom) are deterministic fakes.
 * The production entry covers sign-in, the privacy notice (#114), setup and the
 * device check with every real client. Starting a room from it would reach
 * LiveKit, so the room journeys use the development composition with the
 * scripted room and a seeded synthetic session. See docs/E2E_VERIFICATION.md.
 */

const STATEMENT =
  "SYNTHETIC_E2E_STATEMENT A fictional applicant volunteered in a student clinic.";
const TYPED = "SYNTHETIC_E2E_TYPED_ANSWER A fictional typed reflection.";
// Content that must never leave the page: typed answers, report text and the
// fixture's private markers. The statement may reach only /api/cv/parse.
const PRIVATE_MARKERS = [
  "SYNTHETIC_E2E_STATEMENT",
  "SYNTHETIC_E2E_TYPED_ANSWER",
  "SYNTHETIC_PRIVATE",
  "Tell me about a time you led a team",
  "Typed synthetic answer",
];

const studentA: SyntheticUser = {
  label: "student-a",
  email: "e2e-student-a@example.test",
  code: "E2EA-7Q2M",
  allowance: eligible,
};
const studentB: SyntheticUser = {
  label: "student-b",
  email: "e2e-student-b@example.test",
  code: "E2EB-4K9T",
  allowance: eligible,
};
const usedStudent: SyntheticUser = {
  label: "student-used",
  email: "e2e-student-used@example.test",
  code: "E2EC-8H3W",
  allowance: exhausted,
};

type Observed = { external: string[]; sockets: string[]; logs: string[] };

function observe(page: Page, observed: Observed) {
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (["http:", "https:"].includes(url.protocol) && url.origin !== ORIGIN)
      observed.external.push(url.origin);
  });
  page.on("websocket", (socket) =>
    observed.sockets.push(new URL(socket.url()).host),
  );
  page.on("console", (message) => observed.logs.push(message.text()));
  page.on("pageerror", (error) => observed.logs.push(error.message));
}

const test = base.extend<{ api: SyntheticApi; observed: Observed }>({
  api: async ({ context }, provide) => {
    const api = new SyntheticApi(
      [studentA, studentB, usedStudent],
      PRIVATE_MARKERS,
    );
    await api.install(context);
    await provide(api);
    // Every journey must stay inside the documented contracts and keep
    // private content out of every request except the explicit CV parse.
    expect(api.unexpected, "Unexpected API requests").toEqual([]);
    expect(api.leaks, "Private content sent to the API").toEqual([]);
  },
  observed: [
    async ({ page, context }, provide) => {
      const observed: Observed = { external: [], sockets: [], logs: [] };
      await context.route(
        (url) =>
          ["http:", "https:"].includes(url.protocol) && url.origin !== ORIGIN,
        (route) => route.abort(),
      );
      observe(page, observed);
      context.on("page", (other) => {
        if (other !== page) observe(other, observed);
      });
      await provide(observed);
      expect(observed.external, "Requests left the local origin").toEqual([]);
      // The production entry's Vite client may use the local dev socket only.
      expect(
        observed.sockets.filter((host) => host !== new URL(ORIGIN).host),
      ).toEqual([]);
      const logs = observed.logs.join("\n");
      for (const marker of PRIVATE_MARKERS) expect(logs).not.toContain(marker);
    },
    { auto: true },
  ],
});

test.beforeEach(async ({ page, context }) => {
  await useStaticGraphics(page);
  context.on("page", (other) => void useStaticGraphics(other));
});

/** Serves the e2e harness for every application document in this context. */
async function serveHarness(context: BrowserContext) {
  await context.route(
    (url) =>
      url.origin === ORIGIN &&
      !url.pathname.startsWith("/api/") &&
      !url.pathname.startsWith("/tests/"),
    async (route) => {
      if (route.request().resourceType() !== "document")
        return route.fallback();
      const response = await route.fetch({
        url: `${ORIGIN}/tests/browser/e2e.html`,
      });
      await route.fulfill({ response });
    },
  );
}

async function harnessState(page: Page) {
  return page.evaluate(() => window.e2e.state());
}

async function expectPrivateStateClean(page: Page) {
  const state = await harnessState(page);
  expect(state.violations).toEqual([]);
  expect(state.captures.every((capture) => !capture.video)).toBe(true);
  expect(
    await page.evaluate(() => [localStorage.length, sessionStorage.length]),
  ).toEqual([0, 0]);
  // Only the server's HttpOnly session cookie may exist.
  for (const cookie of await page.context().cookies())
    expect(cookie).toMatchObject({ httpOnly: true });
}

async function setUp(page: Page, { remove = false } = {}) {
  await page.goto("/setup");
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await page.getByRole("button", { name: "Continue to documents" }).click();
  await page
    .getByRole("textbox", { name: "Or paste your personal statement" })
    .fill(STATEMENT);
  await page.getByRole("button", { name: "Review my profile" }).click();
  await expect(
    page.getByRole("heading", { name: "Review your profile" }),
  ).toBeVisible();
  if (remove) {
    await page
      .getByRole("button", { name: /Remove Student clinic volunteer/ })
      .click();
    await expect(
      page.getByText(
        "Your removals have been applied to the interview context.",
      ),
    ).toBeVisible();
  }
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await expect(
    page.getByRole("heading", { name: "Check your audio." }),
  ).toBeVisible();
}

async function startInterview(page: Page) {
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible({ timeout: 15_000 });
}

async function expectMicrophoneOnly(page: Page) {
  await expect
    .poll(
      async () => {
        const { publications, captures, violations } = await harnessState(page);
        return { publications, captures, violations };
      },
      { timeout: 15_000, message: "Only the microphone may be published" },
    )
    .toEqual({
      publications: [{ kind: "audio", source: "microphone" }],
      captures: [{ audio: true, video: false }],
      violations: [],
    });
}

async function readyInterview(
  page: Page,
  context: BrowserContext,
  api: SyntheticApi,
  user: SyntheticUser = studentA,
) {
  await serveHarness(context);
  await api.seedSession(context, user);
  await setUp(page);
  await startInterview(page);
  await expectMicrophoneOnly(page);
}

function activity(page: Page, text: string) {
  return page.locator(".studio-presence").getByRole("status").filter({
    hasText: text,
  });
}

function caption(page: Page) {
  return page.locator(".studio-caption-area");
}

async function interviewId(page: Page): Promise<string> {
  const id = (await harnessState(page)).rooms.at(-1)?.interviewId;
  expect(id).toMatch(/^[0-9a-f-]{36}$/);
  return id!;
}

async function endFromAgent(
  page: Page,
  reason: "completed" | "user_ended" | "hard_stop" | "error",
) {
  await page.evaluate((value) => window.e2e.room().end(value), reason);
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toBeFocused();
}

test("a student can go from format straight to a typed interview without microphone access", async ({
  page,
  context,
  api,
}) => {
  await serveHarness(context);
  await api.seedSession(context, studentA);
  await page.goto("/setup");
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await expect(
    page.getByRole("heading", { name: "Check your audio." }),
  ).toBeVisible();
  expect((await harnessState(page)).rooms).toHaveLength(0);
  await page.getByRole("button", { name: "Join by typing" }).click();
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  expect((await harnessState(page)).captures).toEqual([]);
  await expectPrivateStateClean(page);
});

test("sign-in leads through the privacy notice to setup, and a used allowance reaches Coming Soon feedback without starting", async ({
  page,
  api,
}) => {
  // Sign-in, the notice, setup to the device check and a second student.
  test.setTimeout(60_000);
  // Production entry: real App and every real HTTP client.
  await page.goto("/sign-in");
  await expect(
    page.getByRole("heading", { name: "Pilot sign-in." }),
  ).toBeVisible();
  const email = page.getByLabel("Invited email", { exact: true });
  const code = page.getByLabel("Personal code", { exact: true });
  await expect(email).toBeEnabled();
  await expectNamedControls(page);
  // Keyboard-only submission with a missing code announces the problem.
  await email.focus();
  await page.keyboard.type(studentA.email);
  await page.keyboard.press("Enter");
  const problem = page.getByRole("alert").filter({
    hasText: "We couldn’t sign you in.",
  });
  await expect(problem).toBeVisible();
  await expect(code).toHaveAttribute("aria-invalid", "true");
  // Wrong code: one generic message, no account detail. Submission clears
  // both fields before the request, so the student re-enters them.
  await code.focus();
  await page.keyboard.type("WRNG-0000");
  await page.keyboard.press("Enter");
  await expect(problem).toContainText(
    "That email and code don't match an invited account.",
  );
  await expect(email).toHaveValue("");
  await expect(code).toHaveValue("");
  await email.focus();
  await page.keyboard.type(studentA.email);
  await code.focus();
  await page.keyboard.type(studentA.code);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/privacy$/);
  const notice = page.getByRole("heading", {
    level: 1,
    name: "Before you start: how ShortCoat handles your information",
  });
  await expect(notice).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "An interview is available on your account.",
    }),
  ).toBeVisible();
  const accept = page.getByRole("checkbox", {
    name: "I understand how ShortCoat handles my information.",
  });
  const proceed = page.getByRole("button", { name: "Continue to setup" });
  await expect(accept).not.toBeChecked();
  await expect(proceed).toBeDisabled();
  // Setup cannot be reached around the notice, before or after a reload.
  await page.goto("/setup/device-check");
  await expect(page).toHaveURL(/\/privacy$/);
  await page.reload();
  await expect(notice).toBeVisible();
  expect(api.acknowledgements).toEqual([]);
  await accept.focus();
  await page.keyboard.press("Space");
  await proceed.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/setup$/);
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  expect(api.acknowledgements).toEqual([
    { user: "student-a", keys: ["noticeVersion", "schemaVersion"] },
  ]);
  // Only Internal Medicine can be chosen; a coming-soon tap counts its ID.
  // aria-disabled keeps it focusable: a keyboard tap is counted too.
  await page.getByRole("button", { name: "Psychiatry", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByText(
      "Psychiatry is coming soon. Internal Medicine is available now.",
    ),
  ).toBeVisible();
  await expect
    .poll(() => api.taps)
    .toEqual([{ user: "student-a", props: { specialty: "psychiatry" } }]);
  // Accepted once: a reload goes straight back to setup.
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  // The real setup client reaches the device check; nothing is started here.
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await page.getByRole("button", { name: "Continue to documents" }).click();
  await page
    .getByRole("button", { name: "Continue without documents" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Review your profile" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await expect(
    page.getByRole("heading", { name: "Check your audio." }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Test microphone" }),
  ).toBeVisible();
  await expectNamedControls(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(
    page.locator(".site-header").getByRole("link", { name: /Sign in/ }),
  ).toBeVisible();

  // A different student whose free interview is used goes to Coming Soon.
  await page.goto("/sign-in");
  await page
    .getByLabel("Invited email", { exact: true })
    .fill(usedStudent.email);
  await page
    .getByLabel("Personal code", { exact: true })
    .fill(usedStudent.code);
  await page
    .getByRole("button", { name: "Sign in", exact: true })
    .press("Enter");
  await expect(page).toHaveURL(/\/coming-soon$/);
  await expect(
    page.getByRole("heading", { name: /Paid plans are coming soon/ }),
  ).toBeVisible();
  const form = page.getByRole("region", { name: "Help shape future practice" });
  const pay = form.getByRole("group", {
    name: "Would you pay for another practice interview?",
  });
  await pay.getByRole("radio", { name: "No answer", exact: true }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(
    pay.getByRole("radio", { name: "No", exact: true }),
  ).toBeChecked();
  await form.getByRole("button", { name: "Send feedback" }).focus();
  await page.keyboard.press("Enter");
  await expect(form.getByRole("status")).toContainText(
    "Thank you. Your feedback was received.",
  );
  await expectNamedControls(page);
  // The 30-day survey window is server-owned and survives a reload.
  await page.reload();
  await expect(
    page
      .getByRole("region", { name: "Help shape future practice" })
      .getByText("Feedback is not available again yet."),
  ).toBeVisible();
  expect(api.surveys).toEqual([
    {
      user: "student-used",
      context: "coming_soon",
      keys: ["context", "schemaVersion", "submissionId", "wouldPay"],
    },
  ]);
  // Only the accepted student reached setup; nobody started an interview.
  // (Reading the status and discarding setup on sign-out are not progress.)
  const progress = api.calls.filter((call) =>
    ["/api/privacy/acknowledge", "/api/cv/parse", "/api/cv/review"].includes(
      call.path,
    ),
  );
  expect(progress.length).toBeGreaterThan(0);
  expect(progress.every((call) => call.user === "student-a")).toBe(true);
  expect(
    api.calls.filter((call) => call.path.startsWith("/api/interview")),
  ).toEqual([]);
  expect(api.interviews).toEqual([]);
  expect(
    api.events.every((event) =>
      [
        "visit",
        "setup_started",
        "coming_soon_specialty_tapped",
        "coming_soon_viewed",
      ].includes(event.type),
    ),
  ).toBe(true);
  // Counted once per page load of the real setup (here: after accepting, and
  // after the reload); the dashboard counts distinct visitors, not events.
  expect(
    api.events.filter((event) => event.type === "setup_started"),
  ).toHaveLength(2);
  expect(
    await page.evaluate(() => [localStorage.length, sessionStorage.length]),
  ).toEqual([0, 0]);
});

test("keyboard-only journey from setup through a microphone-only interview, report and PDF", async ({
  page,
  context,
  api,
}) => {
  test.setTimeout(60_000);
  await serveHarness(context);
  await api.seedSession(context, studentA);
  await page.goto("/setup");
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await expectNamedControls(page);
  // Unavailable specialties are visible, disabled and unselectable.
  const specialty = page.getByRole("combobox", { name: "Specialty" });
  await expect(specialty).toHaveValue("internal-medicine");
  await expect(specialty.getByRole("option")).toHaveText(["Internal Medicine"]);
  await expect(
    page
      .getByRole("group", { name: "Coming soon" })
      .getByRole("button", { name: "General Surgery", exact: true }),
  ).toHaveAttribute("aria-disabled", "true");
  await page.getByRole("radio", { name: "IMG", exact: true }).focus();
  await page.keyboard.press("Space");
  await expect(
    page.getByRole("radio", { name: "IMG", exact: true }),
  ).toBeChecked();
  const programType = page.getByRole("combobox", { name: "Program type" });
  await programType.focus();
  await expect(programType).toBeFocused();
  // Native-select ArrowDown commits differently on macOS and Linux Chrome.
  await page.keyboard.type("University-affiliated");
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("combobox", { name: "Program type" }),
  ).toHaveValue("university_affiliated_community");
  await page.getByRole("button", { name: "Continue to format" }).focus();
  await page.keyboard.press("Enter");
  // Validation is announced and returns focus to the first style.
  for (const style of ["Traditional", "Behavioral", "Situational/Ethics"]) {
    await page.getByRole("checkbox", { name: style }).focus();
    await page.keyboard.press("Space");
  }
  await page.getByRole("button", { name: "Add optional details" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toHaveText(
    "Choose at least one interview style.",
  );
  await expect(
    page.getByRole("checkbox", { name: "Traditional" }),
  ).toBeFocused();
  await expect(
    page.getByRole("checkbox", { name: "Traditional" }),
  ).toHaveAttribute("aria-invalid", "true");
  await page.keyboard.press("Space");
  await page.getByRole("radio", { name: "30 minutes" }).focus();
  await page.keyboard.press("Space");
  await page.getByRole("button", { name: "Add optional details" }).focus();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Continue to documents" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Add your experience" }),
  ).toBeVisible();
  await page
    .getByRole("textbox", { name: "Or paste your personal statement" })
    .focus();
  await page.keyboard.insertText(STATEMENT);
  await page.getByRole("button", { name: "Review my profile" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Review your profile" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: /Remove Student clinic volunteer/ })
    .focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByText("Your removals have been applied to the interview context."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue to device check" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Check your audio." }),
  ).toBeVisible();
  // Keyboard activation is the trusted gesture for audio and microphone.
  await page.getByRole("button", { name: "Join with microphone" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible({ timeout: 15_000 });
  await expectMicrophoneOnly(page);
  const id = await interviewId(page);
  await expect(page.getByText("AI interviewer", { exact: true })).toBeVisible();
  await expect(page.getByText("Your camera is off")).toBeVisible();

  // Caption defaults: Dr. Morgan's on, the student's own off.
  await expect(
    page.getByRole("checkbox", { name: "Dr. Morgan’s captions" }),
  ).toBeChecked();
  await expect(
    page.getByRole("checkbox", { name: "My captions" }),
  ).not.toBeChecked();
  await expect(caption(page)).toContainText("Please tell me about yourself.");
  await expect(activity(page, "Dr. Morgan is speaking")).toBeVisible();
  await page.evaluate(() => {
    const room = window.e2e.room();
    room.caption("A fictional answer about clinic teamwork.", "student");
    room.status({ activity: "listening" });
  });
  await expect(activity(page, "Listening to you")).toBeVisible();
  await expect(caption(page)).not.toContainText("A fictional answer");
  await page.getByRole("checkbox", { name: "My captions" }).focus();
  await page.keyboard.press("Space");
  await expect(caption(page)).toContainText("A fictional answer");

  // Controls by keyboard, with readable confirmed states.
  const pause = page.getByRole("button", { name: "Pause interview" });
  await expectReadable(pause);
  await pause.focus();
  await page.keyboard.press("Enter");
  const resume = page.getByRole("button", { name: "Resume interview" });
  await expect(resume).toBeEnabled();
  await expect(activity(page, "Paused")).toBeVisible();
  await expectReadable(resume);
  await resume.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Mute microphone" }).focus();
  await page.keyboard.press("Enter");
  const unmute = page.getByRole("button", { name: "Unmute microphone" });
  await expect(unmute).toHaveAttribute("aria-pressed", "true");
  await expectReadable(unmute);
  await unmute.focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("button", { name: "Mute microphone" }),
  ).toHaveAttribute("aria-pressed", "false");
  await expect(
    page.getByRole("status", { name: "Elapsed interview time" }),
  ).toHaveText(/^\d{2}:\d{2}$/);
  await expectNamedControls(page);

  // Ending requires an accessible confirmation; Escape keeps practicing.
  const end = page.getByRole("button", { name: "End interview", exact: true });
  await expectReadable(end);
  await end.focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("dialog", { name: "End your interview?" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Keep practicing" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(end).toBeFocused();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("button", { name: "Yes, end interview" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toBeFocused();
  await expect(
    page.getByRole("heading", { name: "Preparing your report" }),
  ).toBeVisible();
  await expect.poll(async () => (await harnessState(page)).liveTracks).toBe(0);

  // The agent delivers the report over the room; it is acknowledged once.
  const deliveryId = await page.evaluate(() => window.e2e.deliver("complete"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toBeVisible();
  await expect
    .poll(async () => (await harnessState(page)).rooms.at(-1)?.acks)
    .toEqual([{ schemaVersion: 1, interviewId: id, deliveryId }]);
  await expectNamedControls(page);
  const prepare = page.getByRole("button", { name: "Download PDF" });
  await expectReadable(prepare);
  await prepare.focus();
  await page.keyboard.press("Enter");
  const link = page.getByRole("link", { name: "Download PDF", exact: true });
  await expect(link).toBeVisible({ timeout: 30_000 });
  const pending = page.waitForEvent("download");
  await link.focus();
  await page.keyboard.press("Enter");
  const download = await pending;
  expect(download.suggestedFilename()).toMatch(
    /^Matchwise-Report-Internal-Medicine-\d{4}-\d{2}-\d{2}\.pdf$/,
  );
  const bytes = new Uint8Array(await readFile((await download.path())!));
  const loading = getDocument({ data: bytes, useSystemFonts: false });
  try {
    const pdf = await loading.promise;
    let text = "";
    for (let index = 1; index <= pdf.numPages; index++)
      text += (await (await pdf.getPage(index)).getTextContent()).items
        .map((item) => ("str" in item ? item.str : ""))
        .join(" ");
    expect(text).toContain("Practice reflection");
    expect(text).toContain("Full transcript appendix");
  } finally {
    await loading.destroy();
  }
  await expect(page.getByText(/cannot verify a file was saved/)).toBeVisible();

  // Metadata only: one start, exact start keys, and content-free report events.
  const starts = api.startsFor("student-a");
  expect(starts).toHaveLength(1);
  expect(starts[0]).toMatchObject({
    status: 200,
    keys: [
      "applicantType",
      "programType",
      "schemaVersion",
      "setupId",
      "specialty",
      "styles",
      "targetMinutes",
    ],
  });
  expect(api.interviews).toEqual([
    { id, user: "student-a", setupId: starts[0]!.setupId },
  ]);
  await expect
    .poll(() => api.events)
    .toEqual([
      { user: "student-a", type: "report_viewed", interviewId: id },
      { user: "student-a", type: "pdf_downloaded", interviewId: id },
    ]);
  const room = (await harnessState(page)).rooms.at(-1)!;
  expect(room.controls.map((item) => item.method)).toEqual([
    "mw.pause",
    "mw.resume",
    "mw.mute",
    "mw.unmute",
    "mw.end",
  ]);
  expect(room.controls.every((item) => item.code === "accepted")).toBe(true);
  expect(room.controls.at(-1)!.confirmed).toBe(true);
  await expectPrivateStateClean(page);
});

test("denied microphone falls back to typed answers while Dr. Morgan keeps speaking", async ({
  page,
  context,
  api,
}) => {
  await serveHarness(context);
  await api.seedSession(context, studentA);
  await setUp(page);
  // Actual Chromium permission denial, not a stubbed controller.
  await context.clearPermissions();
  await startInterview(page);
  await expect(
    page.getByText(/Microphone unavailable. You can type your answers/),
  ).toBeVisible();
  const answer = page.getByRole("textbox", { name: "Type your answer" });
  await expect(answer).toBeFocused();
  await expect(
    page.getByRole("button", { name: "Enable microphone" }),
  ).toBeVisible();
  await page.keyboard.insertText(TYPED);
  await page.getByRole("button", { name: "Send answer" }).click();
  await expect(caption(page)).toContainText(
    "What did you learn from that experience?",
  );
  await expect(
    page.getByRole("button", { name: "Send answer" }),
  ).toBeDisabled();
  await expect(answer).toHaveValue("");
  await page.getByRole("checkbox", { name: "My captions" }).check();
  await expect(caption(page).getByText("You · typed")).toBeVisible();
  const state = await harnessState(page);
  expect(state.publications).toEqual([]);
  expect(state.captures).toEqual([{ audio: true, video: false }]);
  expect(state.liveTracks).toBe(0);
  expect(state.rooms.at(-1)!.typed).toEqual([
    {
      requestId: expect.stringMatching(/^[0-9a-f-]{36}$/),
      revision: 0,
      characters: [...TYPED].length,
    },
  ]);
  await expectPrivateStateClean(page);
});

test("interrupted interviewer speech shows only what was spoken and rejects late or forged captions", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  await page.evaluate(() => {
    const room = window.e2e.room();
    room.status({ activity: "speaking" });
    // The agent reports only the words actually spoken before the student
    // interrupted, then listens (FR-17).
    room.caption("Tell me about a time you disagreed with", "interviewer", {
      id: "interrupted_question",
    });
    room.status({ activity: "listening" });
  });
  await expect(activity(page, "Listening to you")).toBeVisible();
  await expect(caption(page)).toContainText(
    "Tell me about a time you disagreed with",
  );
  await page.evaluate(() => {
    const room = window.e2e.room();
    // A late copy of the full planned sentence for the same segment.
    room.caption(
      "Tell me about a time you disagreed with a senior colleague SYNTHETIC_UNSPOKEN.",
      "interviewer",
      { id: "interrupted_question" },
    );
    // A reordered caption older than the one shown.
    room.caption("SYNTHETIC_STALE caption.", "interviewer", {
      timestamp: Date.now() - 60_000,
    });
    // Control text and another participant's stream are never captions.
    room.caption("<<action=close>> SYNTHETIC_CONTROL", "interviewer");
    room.message(
      "lk.transcription",
      "SYNTHETIC_FORGED",
      {},
      "participant-forged",
    );
  });
  await expect(activity(page, "Listening to you")).toBeVisible();
  await expect(caption(page)).toContainText(
    "Tell me about a time you disagreed with",
  );
  await expect(caption(page)).not.toContainText(
    /SYNTHETIC_(UNSPOKEN|STALE|CONTROL|FORGED)/,
  );
  await expectPrivateStateClean(page);
});

test("pause and resume follow confirmed agent state, and the agent's pause limit ends the interview", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  await page
    .getByRole("button", { name: "Type your answer", exact: true })
    .click();
  await page.getByRole("button", { name: "Pause interview" }).click();
  await expect(activity(page, "Paused")).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Type your answer" }),
  ).toBeDisabled();
  // A delayed, older status cannot undo the confirmed pause.
  await page.evaluate(() =>
    window.e2e.room().staleStatus({ paused: false, activity: "listening" }),
  );
  await expect(activity(page, "Paused")).toBeVisible();
  await page.getByRole("button", { name: "Resume interview" }).click();
  await expect(activity(page, "Listening to you")).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Type your answer" }),
  ).toBeEnabled();
  // A lost acknowledgement never shows an unconfirmed paused state.
  await page.evaluate(() => {
    window.e2e.room().lostAck = true;
  });
  await page.getByRole("button", { name: "Pause interview" }).click();
  await expect(page.getByRole("alert")).toContainText("Could not confirm");
  await expect(
    page.getByRole("button", { name: "Pause interview" }),
  ).toBeEnabled();
  await page.evaluate(() => {
    const room = window.e2e.room();
    room.lostAck = false;
    room.status();
  });
  await expect(
    page.getByRole("button", { name: "Resume interview" }),
  ).toBeEnabled();
  // The agent ends a pause after five minutes (#38); the browser follows it.
  await endFromAgent(page, "user_ended");
  await expect(page.getByRole("button", { name: /Resume|Pause/ })).toHaveCount(
    0,
  );
  await expect.poll(async () => (await harnessState(page)).liveTracks).toBe(0);
  await expect(
    page.getByRole("heading", { name: "Preparing your report" }),
  ).toBeVisible();
  const room = (await harnessState(page)).rooms.at(-1)!;
  expect(room.controls.map((item) => [item.method, item.code])).toEqual([
    ["mw.pause", "accepted"],
    ["mw.resume", "accepted"],
    ["mw.pause", "accepted"],
  ]);
});

test("reconnects only on confirmed status and ends without a report after the agent's disconnect bound", async ({
  page,
  context,
  api,
}) => {
  await page.clock.install();
  await readyInterview(page, context, api);
  const pause = page.getByRole("button", { name: "Pause interview" });
  for (let cycle = 0; cycle < 2; cycle++) {
    await page.evaluate(() => window.e2e.room().emit({ kind: "reconnecting" }));
    await expect(activity(page, "Reconnecting")).toBeVisible();
    await expect(pause).toBeDisabled();
    await page.evaluate(() => window.e2e.room().staleStatus({}));
    await expect(pause).toBeDisabled();
    await page.evaluate(() => {
      const room = window.e2e.room();
      room.emit({ kind: "reconnected" });
      room.status();
    });
    await expect(pause).toBeEnabled();
  }
  // Without fresh status for 15 seconds the client stops offering controls.
  await page.evaluate(() => {
    window.e2e.room().heartbeatPaused = true;
  });
  await page.clock.fastForward(16_000);
  await expect(page.getByRole("alert")).toContainText(
    "Waiting for a fresh interview status.",
  );
  await expect(pause).toBeDisabled();
  await page.evaluate(() => window.e2e.room().emit({ kind: "disconnected" }));
  await expect(activity(page, "Reconnecting")).toBeVisible();
  await expect(pause).toBeDisabled();
  // The agent bounds a disconnect (two minutes) by ending with an error and no
  // report, then leaves the room.
  await page.evaluate(() => {
    const room = window.e2e.room();
    room.emit({ kind: "reconnected" });
    room.end("error");
  });
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toBeVisible();
  await page.evaluate(() => window.e2e.room().emit({ kind: "agent_lost" }));
  await expect(
    page.getByRole("heading", { name: "Report delivery ended" }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toContainText(
    "No report can be recovered from storage.",
  );
  await expect.poll(async () => (await harnessState(page)).liveTracks).toBe(0);
  expect((await harnessState(page)).rooms.at(-1)!.acks).toEqual([]);
  await expectPrivateStateClean(page);
});

test("an unverifiable connection closes the session and stops the microphone", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  // The real transport emits `failed` and disposes itself on stream violations.
  await page.evaluate(async () => {
    const room = window.e2e.room();
    room.emit({ kind: "failed" });
    await room.dispose();
  });
  await expect(activity(page, "Connection closed")).toBeVisible();
  await expect(page.getByRole("alert")).toHaveText(
    "The interview connection could not be verified and was closed. Your microphone has been stopped.",
  );
  await expect(
    page.getByRole("button", { name: "Pause interview" }),
  ).toBeDisabled();
  await expect.poll(async () => (await harnessState(page)).liveTracks).toBe(0);
  expect((await harnessState(page)).rooms.at(-1)!.disposed).toBe(true);
});

test("provider failure shows only fixed messages and ends without report content", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  // Provider detail never reaches the page: only the fixed public messages.
  await page.evaluate(() =>
    window.e2e
      .room()
      .error("provider_error", "SYNTHETIC_PRIVATE_PROVIDER_DETAIL"),
  );
  await page.evaluate(() => window.e2e.room().error("provider_error"));
  await expect(page.getByRole("alert")).toHaveText(
    "The interview service encountered a problem.",
  );
  await page.evaluate(() => window.e2e.room().error("technical_failure"));
  await expect(page.getByRole("alert")).toHaveText(
    "The interview ended because of a technical problem.",
  );
  await endFromAgent(page, "error");
  await page.evaluate(() => window.e2e.room().emit({ kind: "agent_lost" }));
  await expect(
    page.getByRole("heading", { name: "Report delivery ended" }),
  ).toBeVisible();
  await expect(page.getByText("SYNTHETIC_PRIVATE_PROVIDER_DETAIL")).toHaveCount(
    0,
  );
  expect(api.startsFor("student-a")).toHaveLength(1);
  await expectPrivateStateClean(page);
});

test("duplicate endings are applied once and a resent report is acknowledged without re-rendering", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  const id = await interviewId(page);
  await page
    .getByRole("button", { name: "End interview", exact: true })
    .click();
  await page.getByRole("button", { name: "Yes, end interview" }).click();
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toBeVisible();
  // The agent's own terminal signal and a retried end arrive afterwards.
  await page.evaluate(async () => {
    const room = window.e2e.room();
    room.end("user_ended");
    await room.control("mw.end", {
      schemaVersion: 1,
      interviewId: room.record.interviewId!,
      requestId: crypto.randomUUID(),
      expectedRevision: 0,
      confirmed: true,
    });
  });
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toHaveCount(1);
  const deliveryId = await page.evaluate(() => window.e2e.deliver("partial"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toBeVisible();
  // The agent resends after a lost ACK, then a different delivery appears.
  await page.evaluate(
    (value) => window.e2e.deliver("partial", value),
    deliveryId,
  );
  const other = await page.evaluate(() => window.e2e.deliver("complete"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toHaveCount(1);
  await expect
    .poll(async () => (await harnessState(page)).rooms.at(-1)?.acks)
    .toEqual([
      { schemaVersion: 1, interviewId: id, deliveryId },
      { schemaVersion: 1, interviewId: id, deliveryId },
    ]);
  expect(other).not.toBe(deliveryId);
  const room = (await harnessState(page)).rooms.at(-1)!;
  expect(room.controls.map((item) => [item.method, item.code])).toEqual([
    ["mw.end", "accepted"],
    ["mw.end", "ended"],
  ]);
  expect(api.startsFor("student-a")).toHaveLength(1);
  await expect
    .poll(() => api.events.filter((event) => event.type === "report_viewed"))
    .toEqual([{ user: "student-a", type: "report_viewed", interviewId: id }]);
});

test("an invalid report is never acknowledged and a valid resend still renders", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  const id = await interviewId(page);
  await endFromAgent(page, "completed");
  await page.evaluate(() => window.e2e.deliverInvalid());
  await expect(
    page.getByRole("heading", { name: "Report could not be validated" }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toContainText(
    "This delivery was not accepted.",
  );
  // A report bound to another interview is ignored, not shown.
  await page.evaluate(() =>
    window.e2e.deliver("complete", crypto.randomUUID(), crypto.randomUUID()),
  );
  await expect(
    page.getByRole("heading", { name: "Report could not be validated" }),
  ).toBeVisible();
  expect((await harnessState(page)).rooms.at(-1)!.acks).toEqual([]);
  const deliveryId = await page.evaluate(() => window.e2e.deliver("complete"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toBeVisible();
  await expect(page.getByText("SYNTHETIC_PRIVATE_RUBRIC")).toHaveCount(0);
  await expect
    .poll(async () => (await harnessState(page)).rooms.at(-1)?.acks)
    .toEqual([{ schemaVersion: 1, interviewId: id, deliveryId }]);
});

test("a report that never arrives waits without a client deadline until the agent leaves", async ({
  page,
  context,
  api,
}) => {
  await page.clock.install();
  await readyInterview(page, context, api);
  await endFromAgent(page, "completed");
  const preparing = page.getByRole("heading", {
    name: "Preparing your report",
  });
  await expect(preparing).toBeVisible();
  // The client invents no generation deadline while the agent is present.
  await page.clock.fastForward(120_000);
  await expect(preparing).toBeVisible();
  // The agent's bounded delivery (#39) gives up and leaves the room.
  await page.evaluate(() => window.e2e.room().emit({ kind: "agent_lost" }));
  await expect(
    page.getByRole("heading", { name: "Report delivery ended" }),
  ).toBeVisible();
  expect((await harnessState(page)).rooms.at(-1)!.acks).toEqual([]);
});

test("refreshed, hidden or reopened report pages cannot recover the report", async ({
  page,
  context,
  api,
}) => {
  await readyInterview(page, context, api);
  await endFromAgent(page, "completed");
  await page.evaluate(() => window.e2e.deliver("complete"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toBeVisible();
  // Leaving before download asks the browser to warn the student.
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => {
    dialogs.push(dialog.type());
    void dialog.accept();
  });
  await page.reload();
  expect(dialogs).toEqual(["beforeunload"]);
  await expect(
    page.getByRole("heading", { name: "No interview is running" }),
  ).toBeVisible();
  await page.goto("/report");
  await expect(
    page.getByRole("heading", { name: "No report available" }),
  ).toBeVisible();
  await expect(page.getByText("Practice reflection")).toHaveCount(0);
  // A second tab in the same session has nothing to recover either.
  const reopened = await context.newPage();
  await reopened.goto("/report");
  await expect(
    reopened.getByRole("heading", { name: "No report available" }),
  ).toBeVisible();
  await reopened.close();
  // Back/forward-cache departure (pagehide) clears an open report too.
  await setUp(page);
  await startInterview(page);
  await endFromAgent(page, "completed");
  await page.evaluate(() => window.e2e.deliver("complete"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
  await expect(
    page.getByRole("heading", { name: "No report available" }),
  ).toBeVisible();
  await expectPrivateStateClean(page);
  expect(api.startsFor("student-a")).toHaveLength(2);
});

test("a second student in the same browser never sees or reuses the first student's setup, interview or report", async ({
  page,
  context,
  api,
}) => {
  await serveHarness(context);
  await api.seedSession(context, studentA);
  // Student A removes a CV item; B's separate setup must not inherit it.
  await setUp(page, { remove: true });
  await startInterview(page);
  await expectMicrophoneOnly(page);
  const first = await interviewId(page);
  await endFromAgent(page, "completed");
  await page.evaluate(() => window.e2e.deliver("complete"));
  await expect(
    page.getByRole("heading", { name: "Practice reflection" }),
  ).toBeVisible();
  page.on("dialog", (dialog) => void dialog.accept());
  // In-app sign-out remounts the application and disposes the interview.
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByText("Practice reflection")).toHaveCount(0);
  await expect
    .poll(async () => (await harnessState(page)).rooms[0]!.disposed)
    .toBe(true);
  // Student B signs in through the real form in the same browser.
  await page.goto("/sign-in");
  await page.getByLabel("Invited email", { exact: true }).fill(studentB.email);
  await page.getByLabel("Personal code", { exact: true }).fill(studentB.code);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/privacy/);
  await page.goto("/interview");
  await expect(
    page.getByRole("heading", { name: "No interview is running" }),
  ).toBeVisible();
  await page.goto("/report");
  await expect(
    page.getByRole("heading", { name: "No report available" }),
  ).toBeVisible();
  await setUp(page);
  // B's review is B's own: A's removal is not applied to it.
  await page.getByRole("button", { name: "Back to profile" }).click();
  await expect(
    page.getByRole("button", { name: /Remove Student clinic volunteer/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await startInterview(page);
  const second = await interviewId(page);
  expect(second).not.toBe(first);
  const aSetups = api.setupIdsFor("student-a");
  const bSetups = api.setupIdsFor("student-b");
  expect(aSetups.length).toBeGreaterThan(0);
  expect(bSetups.length).toBeGreaterThan(0);
  expect(bSetups.filter((id) => aSetups.includes(id))).toEqual([]);
  expect(api.interviews.map((item) => item.user)).toEqual([
    "student-a",
    "student-b",
  ]);
  expect(
    api.events.filter(
      (event) => event.user === "student-b" && event.interviewId === first,
    ),
  ).toEqual([]);
  await expectPrivateStateClean(page);
});

test("unavailable specialties and a busy start are rejected without publishing or a second start", async ({
  page,
  context,
  api,
}) => {
  await serveHarness(context);
  await api.seedSession(context, studentA);
  await page.goto("/setup");
  const specialty = page.getByRole("combobox", { name: "Specialty" });
  await expect(specialty.getByRole("option")).toHaveText(["Internal Medicine"]);
  for (const name of ["General Surgery", "Pediatrics"])
    await expect(
      page
        .getByRole("group", { name: "Coming soon" })
        .getByRole("button", { name, exact: true }),
    ).toHaveAttribute("aria-disabled", "true");
  // The setup UI cannot build such a request, and the real start client
  // refuses one before any network request is made.
  expect(
    await page.evaluate(() => window.e2e.forgeStart("general-surgery")),
  ).toBe("rejected-before-network");
  expect(
    await page.evaluate(() => window.e2e.forgeStart("internal-medicine")),
  ).toBe("constructed");
  api.busy = true;
  await setUp(page);
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await expect(page.getByRole("alert")).toHaveText(
    "Interview start is unavailable. Please try again when setup and access are ready.",
  );
  await expect(
    page.getByRole("button", { name: "Return to setup" }),
  ).toBeVisible();
  const state = await harnessState(page);
  expect(state.captures).toEqual([{ audio: true, video: false }]);
  expect(state.publications).toEqual([]);
  await expect.poll(async () => (await harnessState(page)).liveTracks).toBe(0);
  expect(state.rooms.map((room) => room.disposed)).toEqual([true]);
  expect(api.startsFor("student-a").map((call) => call.status)).toEqual([503]);
  expect(api.interviews).toEqual([]);
  await expectPrivateStateClean(page);
});

test("partial CV facts stay reviewable and personalization cannot continue", async ({
  page,
  context,
  api,
}) => {
  await serveHarness(context);
  await api.seedSession(context, studentA);
  await page.route("**/api/cv/parse", (route) =>
    route.fulfill({
      json: {
        ...syntheticReview(),
        processingOutcome: "PARTIAL",
        interviewReady: false,
        notices: [
          "talking_points_missing",
          "questions_missing",
          "personalization_excluded",
        ],
      },
    }),
  );
  await page.goto("/setup");
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Add optional details" }).click();
  await page.getByRole("button", { name: "Continue to documents" }).click();
  await page
    .getByRole("textbox", { name: "Or paste your personal statement" })
    .fill(STATEMENT);
  await page.getByRole("button", { name: "Review my profile" }).click();
  await expect(
    page.getByRole("heading", { name: "Review your profile" }),
  ).toBeVisible();
  await expect(
    page.getByText("Your personalized interview is not ready.", {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByText("At least two supported personalized questions are needed."),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Remove Student clinic volunteer" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Continue to device check" }),
  ).toBeDisabled();
  expect(api.interviews).toEqual([]);
});
