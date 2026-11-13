import {
  expect,
  test,
  type Locator,
  type Page,
  type TestInfo,
} from "@playwright/test";
import { sampleStatement } from "../fixtures/setup";
import { useStaticGraphics } from "./graphics";

// These journeys assert setup, studio controls, layout and privacy, never 3D
// rendering; see graphics.ts.
test.beforeEach(async ({ page }) => {
  await useStaticGraphics(page);
});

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
  if (await page.getByRole("button", { name: "Continue to format" }).count())
    await page.getByRole("button", { name: "Continue to format" }).click();
  if (
    await page.getByRole("button", { name: "Continue to personalise" }).count()
  )
    await page.getByRole("button", { name: "Continue to personalise" }).click();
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

async function contrast(locator: Locator, boundary = false) {
  const colors = await locator.evaluate((element) => {
    const style = getComputedStyle(element);
    return [style.color, style.backgroundColor, style.borderTopColor];
  });
  const luminance = (value: string) =>
    value
      .match(/[\d.]+/g)!
      .slice(0, 3)
      .map(Number)
      .map((channel) => channel / 255)
      .map((channel) =>
        channel <= 0.04045
          ? channel / 12.92
          : ((channel + 0.055) / 1.055) ** 2.4,
      )
      .reduce(
        (sum, channel, index) =>
          sum + channel * [0.2126, 0.7152, 0.0722][index]!,
        0,
      );
  const ratio = (first: string, second: string) => {
    const values = [luminance(first), luminance(second)].sort((a, b) => a - b);
    return (values[1]! + 0.05) / (values[0]! + 0.05);
  };
  expect(ratio(colors[0]!, colors[1]!)).toBeGreaterThanOrEqual(4.5);
  if (boundary) expect(ratio(colors[2]!, colors[1]!)).toBeGreaterThanOrEqual(3);
}

test("actual App completes synthetic setup, removal, start and interview controls without capturing content", async ({
  page,
}, info) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await screenshot(page, info, "journey-preferences-desktop");
  await page.getByRole("radio", { name: "IMG", exact: true }).check();
  await page
    .getByRole("combobox", { name: "Program type", exact: true })
    .selectOption("community");
  await page.getByRole("button", { name: "Continue to format" }).click();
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
  await page.getByRole("radio", { name: "US DO", exact: true }).check();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Continue to personalise" }).click();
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
    .getByRole("button", { name: "Type your answer", exact: true })
    .click();
  await page
    .getByRole("textbox", { name: "Type your answer", exact: true })
    .fill("A fictional answer for the synthetic demo.");
  await page.getByRole("button", { name: "Send answer" }).click();
  await expect(
    page.getByText(/This is a fixed demonstration response/),
  ).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Type your answer", exact: true }),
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
  await page.getByRole("button", { name: "Continue to format" }).click();
  await page.getByRole("button", { name: "Continue to personalise" }).click();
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
  // Signed out, the notice can be read but not accepted.
  await expect(
    page.getByRole("heading", {
      name: "Before you start: how ShortCoat handles your information",
    }),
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

test("guided panels retain choices and exit cancellation restores its trigger without clearing setup", async ({
  page,
}) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await page.getByRole("radio", { name: "IMG", exact: true }).check();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await expect(
    page.getByRole("heading", {
      name: "Choose your practice mix",
      exact: true,
    }),
  ).toBeFocused();
  await page.getByRole("radio", { name: "30 minutes", exact: true }).check();
  await page
    .getByRole("checkbox", { name: "Behavioral", exact: true })
    .uncheck();
  await page.getByRole("button", { name: "Back to background" }).click();
  await expect(
    page.getByRole("radio", { name: "IMG", exact: true }),
  ).toBeChecked();
  await page.getByRole("button", { name: "Continue to format" }).click();
  await expect(
    page.getByRole("radio", { name: "30 minutes", exact: true }),
  ).toBeChecked();
  await expect(
    page.getByRole("checkbox", { name: "Behavioral", exact: true }),
  ).not.toBeChecked();
  await expect(
    page.getByRole("complementary", { name: "Your session summary" }),
  ).toContainText("30");
  const home = page.getByRole("link", { name: "ShortCoat home" });
  await home.click();
  await expect(
    page.getByRole("dialog", { name: "Leave practice?" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(home).toBeFocused();
  await expect(
    page.getByRole("radio", { name: "30 minutes", exact: true }),
  ).toBeChecked();
  await page.getByRole("button", { name: "Exit practice" }).click();
  await expect(
    page.getByRole("button", { name: "Stay in practice" }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "Leave practice", exact: true })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Find your voice before interview day.",
    }),
  ).toBeVisible();
  await verify();
});

for (const width of [375, 1280, 1440]) {
  test(`studio controls stay in the viewport and typing retains its draft at ${width}px`, async ({
    page,
  }, info) => {
    await page.setViewportSize({
      width,
      height: width === 375 ? 812 : width === 1280 ? 720 : 1000,
    });
    const verify = await privacyBoundary(page);
    await open(page);
    await documents(page);
    await page
      .getByRole("button", { name: "Continue without documents" })
      .click();
    await page
      .getByRole("button", { name: "Continue to device check" })
      .click();
    await page.getByRole("button", { name: "Start interview" }).click();
    for (const name of [
      "Pause interview",
      "Mute microphone",
      "Captions",
      "Type your answer",
      "End interview",
    ]) {
      const control = page.getByRole("button", { name, exact: true });
      await expect(control).toBeInViewport({ ratio: 1 });
    }
    const dock = await page
      .getByRole("group", { name: "Interview controls" })
      .boundingBox();
    for (const content of [
      page.locator(".studio-utterance p"),
      page.locator(".studio-activity"),
      page.locator(".studio-caption-heading"),
    ]) {
      const box = await content.boundingBox();
      expect(box!.y).toBeGreaterThanOrEqual(dock!.y + dock!.height);
    }
    if (width === 1280) {
      await screenshot(page, info, "journey-interview-compact-desktop");
    }
    await page
      .getByRole("button", { name: "Type your answer", exact: true })
      .click();
    const answer = page.getByRole("textbox", {
      name: "Type your answer",
      exact: true,
    });
    await answer.fill("An unsent fictional draft.");
    await page
      .getByRole("button", { name: "Hide typing", exact: true })
      .click();
    await expect(answer).toBeHidden();
    await page
      .getByRole("button", { name: "Type your answer", exact: true })
      .click();
    await expect(answer).toHaveValue("An unsent fictional draft.");
    await page.emulateMedia({
      forcedColors: "active",
      reducedMotion: "reduce",
    });
    await fits(page);
    await page.getByRole("button", { name: "Pause interview" }).focus();
    await expect(
      page.getByRole("button", { name: "Pause interview" }),
    ).toBeFocused();
    await screenshot(page, info, `studio-forced-colors-${width}`);
    await verify();
  });
}

test("enlarged mobile studio keeps text inside controls and the focused composer below the dock", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const verify = await privacyBoundary(page);
  await open(page);
  await documents(page);
  await page
    .getByRole("button", { name: "Continue without documents" })
    .click();
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await page.getByRole("button", { name: "Start interview" }).click();
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await page
    .getByRole("button", { name: "Type your answer", exact: true })
    .click();
  const answer = page.getByRole("textbox", {
    name: "Type your answer",
    exact: true,
  });
  await expect(answer).toBeFocused();
  await fits(page);
  const labels = await page.locator(".studio-control").evaluateAll((controls) =>
    controls.map((control) => {
      const box = control.getBoundingClientRect();
      const label = control.querySelector("span")!.getBoundingClientRect();
      return {
        left: box.left,
        right: box.right,
        textLeft: label.left,
        textRight: label.right,
      };
    }),
  );
  for (const label of labels) {
    expect(label.textLeft).toBeGreaterThanOrEqual(label.left);
    expect(label.textRight).toBeLessThanOrEqual(label.right);
  }
  const answerBox = await answer.boundingBox();
  const dockBox = await page
    .getByRole("group", { name: "Interview controls" })
    .boundingBox();
  expect(answerBox!.y).toBeGreaterThanOrEqual(dockBox!.y + dockBox!.height);
  expect(dockBox!.y).toBeGreaterThanOrEqual(0);
  expect(dockBox!.height).toBeLessThan(900 / 2);
  expect(answerBox!.y + answerBox!.height).toBeLessThanOrEqual(900);
  await screenshot(page, info, "studio-enlarged-mobile");
  await verify();
});

test("light setup and navy typing controls retain readable text and boundaries", async ({
  page,
}, info) => {
  const verify = await privacyBoundary(page);
  await open(page);
  await contrast(
    page.getByRole("combobox", { name: "Program type", exact: true }),
    true,
  );
  await contrast(page.getByRole("button", { name: "Continue to format" }));
  await screenshot(page, info, "journey-preferences-desktop");
  await documents(page);
  await page
    .getByRole("button", { name: "Continue without documents" })
    .click();
  await page.getByRole("button", { name: "Continue to device check" }).click();
  await page.getByRole("button", { name: "Start interview" }).click();
  await page
    .getByRole("button", { name: "Type your answer", exact: true })
    .click();
  await contrast(
    page.getByRole("textbox", { name: "Type your answer", exact: true }),
    true,
  );
  await verify();
});
