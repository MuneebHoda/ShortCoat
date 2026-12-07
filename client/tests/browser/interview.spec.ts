import { expect, test, type Page } from "@playwright/test";

async function startWithMicrophone(page: Page) {
  await page.getByRole("button", { name: "Join with microphone" }).click();
  // controller.start awaits native capture/publication with a 15-second bound.
  // Synchronize on that contract before asserting the room's rendered content.
  // Poll only safe fixture state so a failure identifies the pending phase.
  await expect
    .poll(
      () =>
        page.evaluate(() => {
          const { state, publications, violations } =
            window.interviewHarness.snapshot();
          return {
            stage: state.stage,
            microphone: state.microphone?.status ?? null,
            publications,
            violations,
          };
        }),
      { timeout: 15_000, message: "Native microphone startup must complete" },
    )
    .toEqual({
      stage: "active",
      microphone: "active",
      publications: [{ kind: "audio", source: "microphone" }],
      violations: [],
    });
}

test.beforeEach(async ({ page }) => {
  await page.goto("/tests/browser/interview.html");
  await expect(
    page.getByRole("heading", { name: "Check your audio." }),
  ).toBeVisible();
});

test("interview startup waits for a delayed native microphone", async ({
  page,
}) => {
  await page.evaluate(() => {
    const capture = navigator.mediaDevices.getUserMedia.bind(
      navigator.mediaDevices,
    );
    navigator.mediaDevices.getUserMedia = async (constraints) => {
      await new Promise((resolve) => setTimeout(resolve, 6_000));
      return capture(constraints);
    };
  });
  await startWithMicrophone(page);
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  await page.evaluate(() => window.interviewHarness.dispose());
});

test("a slow join captures on click and publishes only after connection", async ({
  page,
}) => {
  await page.evaluate(() => window.interviewHarness.delayStart(6_200));
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await expect
    .poll(() =>
      page.evaluate(() => window.interviewHarness.snapshot().captures.length),
    )
    .toBe(1);
  expect(
    await page.evaluate(() => window.interviewHarness.snapshot().publications),
  ).toEqual([]);
  await expect
    .poll(
      () =>
        page.evaluate(() => window.interviewHarness.snapshot().publications),
      { timeout: 12_000 },
    )
    .toEqual([{ kind: "audio", source: "microphone" }]);
  await expect(
    page.getByText("Listening to you", { exact: true }),
  ).toBeVisible();
});

test("joining by typing never requests or publishes a microphone", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Join by typing" }).click();
  await expect(
    page.getByRole("textbox", { name: "Type your answer" }),
  ).toBeEnabled();
  const snapshot = await page.evaluate(() =>
    window.interviewHarness.snapshot(),
  );
  expect(snapshot.captures).toEqual([]);
  expect(snapshot.publications).toEqual([]);
  await expect(page.getByText("Listening to you", { exact: true })).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("button", { name: "Enable microphone", exact: true }),
  ).toBeVisible();
});

test("actual interview view uses shared protocol, real microphone controller and safe captions", async ({
  page,
}) => {
  await startWithMicrophone(page);
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  await expect(
    page.getByRole("checkbox", { name: "Dr. Morgan’s captions" }),
  ).toBeChecked();
  await expect(
    page.getByRole("checkbox", { name: "My captions" }),
  ).not.toBeChecked();
  await page.evaluate(() => {
    window.interviewHarness.status({ elapsedSec: 73, revision: 1 });
    window.interviewHarness.caption("A synthetic approved spoken question.");
    window.interviewHarness.caption(
      '<img src=x onerror="window.bad=true">',
      "student",
      true,
    );
    window.interviewHarness.forgedCaption("FORGED_PRIVATE_CONTENT");
    window.interviewHarness.caption("<<action=close>>REJECTED_GENERATION");
  });
  await expect(page.getByLabel("Elapsed interview time")).toHaveText("01:13");
  await expect(
    page.getByText("A synthetic approved spoken question."),
  ).toBeVisible();
  await expect(page.getByText("FORGED_PRIVATE_CONTENT")).toHaveCount(0);
  await expect(page.getByText(/REJECTED_GENERATION/)).toHaveCount(0);
  await expect(page.locator(".caption-area img")).toHaveCount(0);
  await expect(page.getByText(/<img src=x/)).toHaveCount(0);
  await page.getByRole("checkbox", { name: "My captions" }).check();
  await expect(
    page.getByText('<img src=x onerror="window.bad=true">'),
  ).toBeVisible();
  await page.getByRole("checkbox", { name: "Dr. Morgan’s captions" }).uncheck();
  await expect(
    page.getByText("A synthetic approved spoken question."),
  ).toHaveCount(0);
  const snapshot = await page.evaluate(() =>
    window.interviewHarness.snapshot(),
  );
  expect(snapshot.captures).toEqual([{ audio: true, video: false }]);
  expect(snapshot.publications).toEqual([
    { kind: "audio", source: "microphone" },
  ]);
  expect(snapshot.operations.slice(0, 3)).toEqual([
    "audio-unlock",
    "http-start-fake",
    "connect",
  ]);
  expect(snapshot.violations).toEqual([]);
  expect(snapshot.controls).toEqual([]);
  await page.evaluate(() => window.interviewHarness.dispose());
});

test("denied microphone gives one typed turn with provenance, without content persistence", async ({
  page,
}) => {
  await page.evaluate(() => window.interviewHarness.denyMicrophone(true));
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await expect(
    page.getByText(/Microphone unavailable. You can type/),
  ).toBeVisible();
  await page
    .getByRole("textbox", { name: "Type your answer" })
    .fill("A synthetic typed answer.");
  await page.getByRole("button", { name: "Send answer" }).click();
  await expect(
    page.getByRole("button", { name: "Waiting for response…" }),
  ).toBeDisabled();
  const snapshot = await page.evaluate(() =>
    window.interviewHarness.snapshot(),
  );
  expect(snapshot.typed).toHaveLength(1);
  expect(snapshot.typed[0]).toMatchObject({
    text: "A synthetic typed answer.",
    typed: true,
    expectedRevision: 0,
  });
  expect(snapshot.violations).toEqual([]);
  expect(snapshot.publications).toEqual([]);
  expect(page.url()).not.toContain("answer");
  await page.evaluate(() =>
    window.interviewHarness.status({ revision: 1, activity: "thinking" }),
  );
  const activity = page.locator(".studio-activity");
  await expect(activity).toHaveText("Preparing the next reply");
  await expect(activity).toHaveAttribute("data-activity", "thinking");
  await page.evaluate(() =>
    window.interviewHarness.status({ revision: 2, activity: "listening" }),
  );
  await expect(activity).not.toHaveText("Preparing the next reply");
  await expect(
    page.getByRole("textbox", { name: "Type your answer" }),
  ).toBeEnabled();
});

test("keyboard controls acknowledge pause/mute and require an accessible end confirmation", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Join with microphone" }).focus();
  await page.keyboard.press("Enter");
  await page
    .getByRole("button", { name: "Type your answer", exact: true })
    .click();
  const pause = page.getByRole("button", { name: "Pause interview" });
  await pause.focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("button", { name: "Resume interview" }),
  ).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Type your answer" }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Resume interview" }).click();
  await page.getByRole("button", { name: "Mute microphone" }).click();
  await expect(
    page.getByRole("button", { name: "Unmute microphone" }),
  ).toHaveAttribute("aria-pressed", "true");
  await page
    .getByRole("button", { name: "End interview", exact: true })
    .click();
  await expect(
    page.getByRole("dialog", { name: "End your interview?" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Keep practicing" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: "End interview", exact: true }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "End interview", exact: true })
    .click();
  await page.getByRole("button", { name: "Yes, end interview" }).click();
  await expect(
    page.getByRole("heading", { name: "Thank you for practicing." }),
  ).toBeFocused();
  const snapshot = await page.evaluate(() =>
    window.interviewHarness.snapshot(),
  );
  expect(snapshot.controls.map((item) => item.method)).toEqual([
    "mw.pause",
    "mw.resume",
    "mw.mute",
    "mw.end",
  ]);
  expect(snapshot.controls.at(-1)?.request.confirmed).toBe(true);
  expect(snapshot.allTracksStopped).toBe(true);
  expect(snapshot.violations).toEqual([]);
  await page.evaluate(() => {
    window.interviewHarness.reconnect();
    window.interviewHarness.status({
      phase: "open",
      activity: "listening",
      reason: null,
    });
  });
  await expect(
    page.getByText("Interview ended", { exact: true }),
  ).toBeVisible();
});

test("lost acknowledgements and reconnect never show an unconfirmed active control state", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await page.evaluate(() => window.interviewHarness.lostAck(true));
  await page.getByRole("button", { name: "Pause interview" }).click();
  await expect(page.getByRole("alert")).toContainText("Could not confirm");
  await expect(
    page.getByRole("button", { name: "Pause interview" }),
  ).toBeEnabled();
  await page.evaluate(() => window.interviewHarness.reconnect());
  await expect(page.getByText("Reconnecting", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Pause interview" }),
  ).toBeDisabled();
  await page.evaluate(() => window.interviewHarness.status({}));
  await expect(
    page.getByRole("button", { name: "Resume interview" }),
  ).toBeEnabled();
  await expect(page.getByText("Paused", { exact: true })).toBeVisible();
});

test("small and landscape viewports keep captions, keyboard focus and controls usable", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("button", { name: "Join with microphone" }).click();
  await page.evaluate(() =>
    window.interviewHarness.caption(
      "A synthetic caption with clear, readable text.",
    ),
  );
  await expect(
    page.getByRole("heading", { name: "Interview with Dr. Morgan" }),
  ).toBeVisible();
  await expect(
    page.getByText("A synthetic caption with clear, readable text."),
  ).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  if (process.env.SHORTCOAT_VISUAL_REVIEW === "1") {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.screenshot({
      path: "/tmp/shortcoat-interview-desktop.png",
      fullPage: true,
    });
    await page.setViewportSize({ width: 375, height: 812 });
    await page.evaluate(async () => {
      window.scrollTo(0, 0);
      await new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      });
    });
    await page.screenshot({
      path: "/tmp/shortcoat-interview-mobile.png",
      fullPage: true,
    });
  }
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.getByRole("button", { name: "Pause interview" }).focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Shift+Tab");
  expect(
    await page
      .getByRole("button", { name: "Pause interview" })
      .evaluate((node) => getComputedStyle(node).outlineStyle),
  ).not.toBe("none");
  await page.setViewportSize({ width: 812, height: 375 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await expect(
    page.getByRole("button", { name: "End interview", exact: true }),
  ).toBeEnabled();
});
