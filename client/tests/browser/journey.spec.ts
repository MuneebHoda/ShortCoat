import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { sampleStatement } from "../fixtures/setup";

async function privacyBoundary(page: Page) {
  const apiRequests: string[] = [];
  const externalRequests: string[] = [];
  const logs: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/")) apiRequests.push(url.pathname);
    if (url.hostname !== "127.0.0.1") externalRequests.push(url.origin);
  });
  page.on("console", (message) => logs.push(message.text()));
  page.on("pageerror", (error) => logs.push(error.message));
  await page.addInitScript(() => {
    const violations: string[] = [];
    Object.assign(window, { setupPrivacyViolations: violations });
    const blocked = (kind: string): never => {
      violations.push(kind);
      throw new Error("Synthetic journey privacy boundary");
    };
    Storage.prototype.setItem = () => blocked("storage");
    IDBFactory.prototype.open = () => blocked("indexeddb");
    if (typeof CacheStorage !== "undefined")
      CacheStorage.prototype.open = () => blocked("cache");
    navigator.mediaDevices.getUserMedia = async () => blocked("capture");
    Object.defineProperty(navigator, "sendBeacon", {
      value: () => blocked("beacon"),
    });
    Object.defineProperty(navigator.mediaDevices, "getDisplayMedia", {
      value: () => blocked("screen"),
    });
    if (navigator.serviceWorker)
      navigator.serviceWorker.register = async () => blocked("service-worker");
  });
  return async () => {
    expect(apiRequests).toEqual([]);
    expect(externalRequests).toEqual([]);
    expect(logs.join("\n")).not.toContain(sampleStatement);
    expect(logs.join("\n")).not.toMatch(
      /Example College|Example Clinic|Student clinic volunteer|Synthetic journey privacy boundary/,
    );
    expect(
      await page.evaluate(
        () =>
          (window as unknown as { setupPrivacyViolations: string[] })
            .setupPrivacyViolations,
      ),
    ).toEqual([]);
    expect(
      await page.evaluate(() => [localStorage.length, sessionStorage.length]),
    ).toEqual([0, 0]);
  };
}

async function open(page: Page) {
  await page.goto("/setup?demo=1");
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await expect(
    page.getByText("Synthetic interview demo", { exact: true }),
  ).toBeVisible();
}
async function documents(page: Page) {
  await page.getByRole("button", { name: "Continue to documents" }).click();
  await expect(
    page.getByRole("heading", { name: "Add your experience" }),
  ).toBeVisible();
}
async function review(page: Page) {
  await documents(page);
  await page.getByRole("button", { name: "Use sample statement" }).click();
  await page.getByRole("button", { name: "Review my profile" }).click();
  await expect(
    page.getByRole("heading", { name: "Review your profile" }),
  ).toBeVisible();
}
async function screenshot(page: Page, info: TestInfo, name: string) {
  await info.attach(name, {
    body: await page.screenshot({
      path: info.outputPath(`${name}.png`),
      fullPage: true,
      animations: "disabled",
    }),
    contentType: "image/png",
  });
}
async function fits(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
}

test("actual App completes synthetic setup, removal, start and interview controls without capturing content", async ({
  page,
}, info) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await screenshot(page, info, "journey-preferences-desktop");
  await page
    .getByRole("combobox", { name: "Applicant type", exact: true })
    .selectOption("img");
  await page
    .getByRole("combobox", { name: "Program type", exact: true })
    .selectOption("community");
  await page.getByRole("radio", { name: "30 minutes" }).check();
  await documents(page);
  await expect(page.getByLabel(/^CV \(/)).toBeDisabled();
  await expect(page.getByLabel(/^Personal statement \(/)).toBeDisabled();
  await expect(
    page.getByLabel("Or paste your personal statement"),
  ).toHaveAttribute("readonly", "");
  await page.getByRole("button", { name: "Use sample statement" }).click();
  await screenshot(page, info, "journey-documents-desktop");
  await page.getByRole("button", { name: "Review my profile" }).click();
  await expect(
    page.getByText("Medical degree · Example College"),
  ).toBeVisible();
  await page
    .getByRole("button", { name: /Remove Student clinic volunteer/ })
    .click();
  await expect(
    page.getByText(/Student clinic volunteer · Example Clinic/),
  ).toHaveCount(0);
  await expect(
    page.getByText(
      "Teamwork in a student clinic · Fictional service experience",
    ),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Refresh profile" }).click();
  await expect(page.getByText(/Your removals have been applied/)).toBeVisible();
  await screenshot(page, info, "journey-review-desktop");
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await expect(
    page.getByRole("heading", { name: "Check your audio." }),
  ).toBeVisible();
  await screenshot(page, info, "journey-device-desktop");
  await page.getByRole("button", { name: "Start interview" }).click();
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  await expect(
    page.getByText(/Demo interviewer: introduce your fictional applicant/),
  ).toBeVisible();
  await screenshot(page, info, "journey-interview-desktop");
  await page.getByRole("button", { name: "Pause interview" }).click();
  await expect(
    page.getByRole("button", { name: "Resume interview" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Resume interview" }).click();
  await page.getByRole("button", { name: "Mute microphone" }).click();
  await expect(
    page.getByRole("button", { name: "Unmute microphone" }),
  ).toBeEnabled();
  await page
    .getByRole("button", { name: "End interview", exact: true })
    .click();
  await expect(
    page.getByRole("dialog", { name: "End your interview?" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Yes, end interview" }).click();
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Return to setup" }).click();
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await verify();
});

test("mobile keyboard journey supports skipping documents and typed synthetic answers", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const verify = await privacyBoundary(page);
  await open(page);
  await page
    .getByRole("combobox", { name: "Applicant type", exact: true })
    .selectOption("us_do");
  await page.getByRole("button", { name: "Continue to documents" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Add your experience" }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "Continue without documents" })
    .click();
  await expect(page.getByText(/No documents added/)).toBeVisible();
  await fits(page);
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await page.getByRole("button", { name: "Start interview" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  await page
    .getByLabel("Type your answer", { exact: true })
    .fill("A fictional answer for the synthetic demo.");
  await page.getByRole("button", { name: "Send answer" }).click();
  await expect(
    page.getByText(/This is a fixed demonstration response/),
  ).toBeVisible();
  await expect(
    page.getByLabel("Type your answer", { exact: true }),
  ).toHaveValue("");
  await expect(
    page.getByText("Answer sent. Waiting for Dr. Morgan to respond.", {
      exact: true,
    }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Waiting for response…" }),
  ).toHaveCount(0);
  await fits(page);
  await screenshot(page, info, "journey-interview-mobile");
  await page
    .getByRole("button", { name: "End interview", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: "End interview", exact: true }),
  ).toBeFocused();
  await verify();
});

test("removals survive history navigation and disposed device controllers cannot restart", async ({
  page,
}) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await review(page);
  await page.getByRole("button", { name: /Remove Medical degree/ }).click();
  await expect(page.getByText("Medical degree · Example College")).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await page.getByRole("button", { name: "Back to profile" }).click();
  await expect(page.getByText("Medical degree · Example College")).toHaveCount(
    0,
  );
  await page.getByRole("button", { name: "Refresh profile" }).click();
  await expect(page.getByText("Medical degree · Example College")).toHaveCount(
    0,
  );
  await page.goBack();
  await expect(
    page.getByRole("heading", { name: "Complete your setup first" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Start interview" }),
  ).toHaveCount(0);
  await page.goForward();
  await expect(
    page.getByRole("heading", { name: "Review your profile" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Clear setup and start again" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await verify();
});

test("clearing and sign-out remove private views while the public privacy hold remains", async ({
  page,
}) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await page
    .getByRole("checkbox", { name: "Tailor to a specific program" })
    .check();
  await page
    .getByLabel("Program name", { exact: true })
    .fill("Fictional Test Program");
  await page
    .getByLabel("Program notes (optional)", { exact: true })
    .fill("Fictional program context only");
  await page
    .getByRole("checkbox", { name: "Tailor to a specific program" })
    .uncheck();
  await expect(page.getByLabel("Program name", { exact: true })).toHaveCount(0);
  await review(page);
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByText(/You’re signed out/)).toBeVisible();
  await expect(page.getByText("Medical degree · Example College")).toHaveCount(
    0,
  );
  await page
    .getByRole("link", { name: "Privacy", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("heading", { name: "Pilot privacy status." }),
  ).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await expect(
    page.getByRole("button", {
      name: /acknowledge|accept|continue|start interview/i,
    }),
  ).toHaveCount(0);
  await verify();
});

test("small and enlarged-text setup remains readable with reduced motion", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const verify = await privacyBoundary(page);
  await open(page);
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await fits(page);
  await screenshot(page, info, "journey-preferences-enlarged");
  await review(page);
  await fits(page);
  const profileRows = await page
    .locator(".profile-facts li")
    .evaluateAll((rows) =>
      rows.map((row) => {
        const text = row.querySelector(":scope > div")!.getBoundingClientRect();
        const button = row.querySelector("button")!.getBoundingClientRect();
        return {
          rowWidth: row.getBoundingClientRect().width,
          textWidth: text.width,
          textBottom: text.bottom,
          buttonTop: button.top,
        };
      }),
    );
  expect(profileRows.length).toBeGreaterThan(0);
  for (const row of profileRows) {
    expect(row.textWidth).toBeGreaterThanOrEqual(row.rowWidth * 0.8);
    expect(row.buttonTop).toBeGreaterThanOrEqual(row.textBottom);
  }
  await screenshot(page, info, "journey-review-mobile");
  await verify();
});

test("leaving an active interview never offers an enabled stale start button", async ({
  page,
}) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await documents(page);
  await page
    .getByRole("button", { name: "Continue without documents" })
    .click();
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await page.getByRole("button", { name: "Start interview" }).click();
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  await page.goBack();
  const start = page.getByRole("button", { name: "Start interview" });
  await expect
    .poll(async () => (await start.count()) === 0 || (await start.isDisabled()))
    .toBe(true);
  await page.getByRole("button", { name: "Return to setup" }).click();
  await expect(
    page.getByRole("heading", { name: "Set up your interview" }),
  ).toBeVisible();
  await verify();
});
