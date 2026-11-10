import { expect, test, type Page } from "@playwright/test";
import fixture from "../../src/admin/preview.json" with { type: "json" };
import { useStaticGraphics } from "./graphics";

const email = "synthetic-admin-recipient@example.invalid";
const code = "ABCD-EFGH";
test.beforeEach(async ({ page }) => {
  await useStaticGraphics(page);
});
async function install(page: Page, status = 200) {
  const grants: { email: string; requestId: string }[] = [];
  const filters: URLSearchParams[] = [];
  const consoleText: string[] = [];
  page.on("console", (message) => consoleText.push(message.text()));
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/events") return route.fulfill({ status: 204 });
    if (path === "/api/config")
      return route.fulfill({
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
        status: status === 401 ? 401 : 200,
        json: { authenticated: true, isAdmin: status === 200 },
      });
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
  return { grants, filters, consoleText };
}

test("admin filters, aggregate export and retry-safe pilot tools", async ({
  page,
}, info) => {
  const state = await install(page);
  await page.goto("/admin");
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
    page.getByRole("button", { name: "Apply filters" }),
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
    .getByRole("heading", { name: "Pilot dashboard" })
    .scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("admin-mobile.png") });
});

for (const status of [401, 403]) {
  test(`admin API denial ${status} leaves no metrics or mutation forms`, async ({
    page,
  }) => {
    await install(page, status);
    await page.goto("/admin");
    await expect(
      page.getByRole("heading", { name: "Pilot dashboard" }),
    ).toBeVisible();
    await expect(page.getByRole("alert")).toContainText(
      status === 401
        ? "Sign in to access the pilot dashboard."
        : "Administrator access is required.",
    );
    await expect(page.getByRole("table")).toHaveCount(0);
    await expect(page.getByLabel("Email for sign-in code")).toHaveCount(0);
  });
}
