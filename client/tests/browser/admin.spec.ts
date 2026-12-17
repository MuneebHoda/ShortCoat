import { expect, test, type Page } from "@playwright/test";
import fixture from "../../src/admin/preview.json" with { type: "json" };
import { useStaticGraphics } from "./graphics";

const email = "synthetic-admin-recipient@example.invalid";
const code = "ABCD-EFGH";
test.beforeEach(async ({ page }) => {
  await useStaticGraphics(page);
});
async function install(page: Page, status = 200, paused = false) {
  const grants: { email: string; requestId: string }[] = [];
  const filters: URLSearchParams[] = [];
  const consoleText: string[] = [];
  const paths: string[] = [];
  let signedIn = status !== 401;
  page.on("console", (message) => consoleText.push(message.text()));
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    paths.push(path);
    if (path === "/api/events") return route.fulfill({ status: 204 });
    if (path === "/api/config")
      return route.fulfill({
        headers: paused ? { "X-ShortCoat-Interviews": "paused" } : {},
        json: {
          appName: "ShortCoat",
          personaName: "Dr. Morgan",
          specialties: [
            {
              id: "internal-medicine",
              name: "Internal Medicine",
              status: "active",
            },
            {
              id: "general-surgery",
              name: "General Surgery",
              status: "coming_soon",
            },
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
        },
      });
    if (path === "/api/auth/me")
      return route.fulfill({
        status: signedIn ? 200 : 401,
        json: { authenticated: true, isAdmin: status === 200 },
      });
    if (path === "/api/auth/logout") {
      signedIn = false;
      return route.fulfill({ json: { authenticated: false, isAdmin: false } });
    }
    if (path === "/api/allowance")
      return route.fulfill({
        json: {
          canStart: true,
          reason: null,
          nextFreeAt: null,
          hasGrant: false,
        },
      });
    if (path.startsWith("/api/admin/") && status !== 200)
      return route.fulfill({
        status,
        json: { code: status === 401 ? "unauthorized" : "forbidden" },
      });
    if (path === "/api/admin/metrics") {
      filters.push(url.searchParams);
      return route.fulfill({
        json: {
          ...fixture,
          filters: {
            start: url.searchParams.get("start"),
            end: url.searchParams.get("end"),
            specialty: url.searchParams.get("specialty"),
          },
        },
      });
    }
    if (path === "/api/admin/export.csv") {
      filters.push(url.searchParams);
      return route.fulfill({
        headers: { "Content-Type": "text/csv" },
        body: "table,start,end,specialty,row,column,value\r\ncosts,2026-11-01,2026-11-02,general-surgery,1,Known USD subtotal,2.0\r\n",
      });
    }
    if (path === "/api/admin/generate-code")
      return route.fulfill({ json: { code } });
    if (path === "/api/admin/grant-extra") {
      grants.push(
        request.postDataJSON() as { email: string; requestId: string },
      );
      return route.fulfill({
        status: grants.length === 1 ? 503 : 200,
        json: grants.length === 1 ? { code: "unavailable" } : { granted: true },
      });
    }
    return route.fulfill({ status: 404, json: { code: "unavailable" } });
  });
  function loseAccess(denial: 401 | 403) {
    status = denial;
    signedIn = denial !== 401;
  }
  return { grants, filters, consoleText, paths, loseAccess };
}

test("paused staff see charts and invitations only, then lose staff tools on a role change", async ({
  page,
}) => {
  const state = await install(page, 200, true);
  await page.goto("/sign-in");
  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByText("Interviews are paused.")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Interview activity" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /availability|export|grant/i }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Invitations" }).click();
  await expect(page.getByRole("form", { name: "Session grants" })).toHaveCount(
    0,
  );
  await page.getByLabel("Email for sign-in code").fill(email);
  await page.getByRole("button", { name: "Generate sign-in code" }).click();
  await expect(page.getByText(code, { exact: true })).toBeVisible();
  state.loseAccess(403);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page).toHaveURL(/\/setup$/);
  await expect(
    page.getByRole("heading", { name: "Interviews are paused" }),
  ).toBeVisible();
  await expect(page.getByText(code, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Invitations" })).toHaveCount(
    0,
  );
  expect(new Set(state.paths)).toEqual(
    new Set([
      "/api/config",
      "/api/auth/me",
      "/api/admin/metrics",
      "/api/admin/generate-code",
    ]),
  );
});

test("admin filters, aggregate export and retry-safe pilot tools", async ({
  page,
}, info) => {
  const state = await install(page);
  await page.goto("/admin");
  await expect(page.getByRole("form", { name: "Sign-in codes" })).toBeVisible();
  await expect(
    page.getByRole("form", { name: "Session grants" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
  expect(state.filters).toHaveLength(0);
  await page.getByRole("button", { name: "Reports & analytics" }).click();
  await expect(page.getByRole("table")).toHaveCount(15);
  await expect(page.getByText("Draft content in use")).toBeVisible();
  await page.getByLabel("From (UTC)").fill("2026-11-01");
  await page.getByLabel("Through (UTC)").fill("2026-11-02");
  await page
    .getByRole("combobox", { name: "Specialty", exact: true })
    .selectOption("general-surgery");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(
    page.getByText(
      "Period: 2026-11-01 through 2026-11-02 UTC · general-surgery",
    ),
  ).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export aggregate CSV" }).click();
  expect((await download).suggestedFilename()).toBe("shortcoat-aggregates.csv");
  expect(state.filters.at(-1)?.get("specialty")).toBe("general-surgery");
  await page.getByRole("button", { name: "Access & grants" }).click();
  await page.getByLabel("Email for sign-in code").fill(email);
  await page.getByRole("button", { name: "Generate sign-in code" }).click();
  await expect(page.getByText(code, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Clear code" }).click();
  await expect(page.getByText(code, { exact: true })).toHaveCount(0);
  await page.getByLabel("Email for extra interview").fill(email);
  await page.getByRole("button", { name: "Grant one more interview" }).click();
  await expect(
    page.getByRole("button", { name: "Retry the same grant" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Reports & analytics" }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Retry the same grant" }).click();
  await expect(page.getByText("One extra interview granted.")).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(state.grants).toHaveLength(2);
  expect(state.grants[0]).toEqual(state.grants[1]);
  expect(state.consoleText.join(" ")).not.toContain(email);
  expect(state.consoleText.join(" ")).not.toContain(code);
  expect(
    await page.evaluate(() =>
      JSON.stringify([
        Object.entries(localStorage),
        Object.entries(sessionStorage),
      ]),
    ),
  ).not.toContain(email);
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBe(true);
  await page
    .getByRole("heading", { name: "Administration" })
    .scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("admin-mobile.png") });
});

test("mobile report bars retain their scale and the table picker transfers focus", async ({
  page,
}) => {
  await install(page);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/admin");
  await page.getByRole("button", { name: "Reports & analytics" }).click();
  const bars = page.locator(".insights-days li").first().locator("span");
  await expect(bars).toHaveCount(2);
  const [started, completed] = await bars.evaluateAll((items) =>
    items.map((item) => item.getBoundingClientRect().width),
  );
  // The first fixture date has two starts and one completion.
  expect(completed).toBeGreaterThan(0);
  expect(started).toBeCloseTo(completed * 2, 0);
  await page.getByLabel("Choose a report").selectOption("daily");
  await page.getByRole("button", { name: "Go to table" }).click();
  await expect(
    page.getByRole("heading", { name: "Usage over time" }),
  ).toBeFocused();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(375);
});

test("staff can switch sections by keyboard on a narrow screen without retaining a code", async ({
  page,
  browserName,
}) => {
  // Safari's default macOS keyboard mode uses Option+Tab for clickable controls.
  const tab =
    browserName === "webkit" && process.platform === "darwin"
      ? "Alt+Tab"
      : "Tab";
  const state = await install(page);
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("/setup");
  await expect(page).toHaveURL(/\/admin$/);
  const access = page.getByRole("button", { name: "Access & grants" });
  const reports = page.getByRole("button", { name: "Reports & analytics" });
  const admission = page.getByRole("button", {
    name: "Interview availability",
  });
  await expect(access).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Email for sign-in code").fill(email);
  await page.getByLabel("Email for sign-in code").press("Enter");
  await expect(page.getByText(code, { exact: true })).toBeVisible();
  await access.focus();
  await page.keyboard.press(tab);
  await expect(reports).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(reports).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("table")).toHaveCount(15);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBe(true);
  await page.keyboard.press(tab);
  await expect(admission).toBeFocused();
  await page.keyboard.press(`Shift+${tab}`);
  await page.keyboard.press(`Shift+${tab}`);
  await expect(access).toBeFocused();
  await page.keyboard.press("Space");
  await expect(page.getByText(code, { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Email for sign-in code")).toHaveValue("");
  await expect(
    page.getByRole("form", { name: "Session grants" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  ).toBe(true);
  expect(
    state.paths.filter((path) =>
      /^\/api\/(allowance|privacy|interview|survey|cv)\b/.test(path),
    ),
  ).toEqual([]);
  await expect(
    page.locator('a[href^="/setup"], a[href^="/interview"]'),
  ).toHaveCount(0);
  await page.getByLabel("Email for sign-in code").fill(email);
  await page.getByLabel("Email for sign-in code").press("Enter");
  await expect(page.getByText(code, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(
    page.getByRole("heading", { name: "Staff sign-in" }),
  ).toBeVisible();
  await expect(page.getByText(code, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("form", { name: "Session grants" })).toHaveCount(
    0,
  );
});

for (const status of [401, 403] as const) {
  test(`rechecks the staff session on an administrative API ${status}`, async ({
    page,
  }) => {
    const state = await install(page);
    await page.goto("/admin");
    await page.getByLabel("Email for sign-in code").fill(email);
    await page.getByLabel("Email for sign-in code").press("Enter");
    await expect(page.getByText(code, { exact: true })).toBeVisible();
    state.loseAccess(status);
    const recheck = page.waitForResponse(
      (response) => new URL(response.url()).pathname === "/api/auth/me",
    );
    await page.getByLabel("Email for extra interview").fill(email);
    await page.getByLabel("Email for extra interview").press("Enter");
    await recheck;
    if (status === 401) {
      await expect(
        page.getByRole("heading", { name: "Staff sign-in" }),
      ).toBeVisible();
    } else {
      await expect(
        page.getByRole("link", { name: "Return to overview" }),
      ).toBeVisible();
      await expect(page.getByRole("alert")).toContainText(
        "Administrator access is required.",
      );
    }
    await expect(page).toHaveURL(/\/admin$/);
    await expect(page.getByText(code, { exact: true })).toHaveCount(0);
    await expect(
      page.getByRole("form", { name: "Session grants" }),
    ).toHaveCount(0);
    expect(state.paths).not.toContain("/api/allowance");
  });

  test(`admin API denial ${status} leaves no metrics or mutation forms`, async ({
    page,
  }) => {
    await install(page, status);
    await page.goto("/admin");
    await expect(
      page.getByRole("heading", { name: "Administration" }),
    ).toBeVisible();
    await expect(page.getByRole("alert")).toContainText(
      status === 401
        ? "Sign in to access administration."
        : "Administrator access is required.",
    );
    await expect(page.getByRole("table")).toHaveCount(0);
    await expect(page.getByLabel("Email for sign-in code")).toHaveCount(0);
  });
}
