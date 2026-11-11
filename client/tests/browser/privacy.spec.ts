import { expect, test } from "@playwright/test";
import type {} from "./report-harness";

test("privacy spies detect deliberate storage and network leaks before exercising cleanup", async ({
  page,
}) => {
  await page.goto("/tests/browser/report.html");
  const detected = await page.evaluate(() => {
    const canary = "SYNTHETIC_PRIVATE_NEGATIVE_BROWSER_CANARY";
    const probes = [
      () => localStorage.setItem("private", canary),
      () => sessionStorage.setItem("private", canary),
      () => indexedDB.open(canary),
      () => caches.open(canary),
      () => navigator.sendBeacon("/api/events", canary),
      () => fetch("/api/events", { method: "POST", body: canary }),
      () => new XMLHttpRequest().send(canary),
      () => new WebSocket("wss://synthetic.invalid"),
    ];
    for (const probe of probes) {
      try {
        probe();
      } catch {
        // Expected: the harness records the sink and stops before any I/O.
      }
    }
    return window.reportHarness.state().violations;
  });
  expect(detected).toEqual([
    "storage",
    "storage",
    "indexeddb",
    "cache",
    "beacon",
    "fetch",
    "xhr",
    "WebSocket",
  ]);
  await page.reload();
  await page.evaluate(() => window.reportHarness.deliver("partial"));
  await expect(
    page.getByRole("button", { name: "Download PDF" }),
  ).toBeVisible();
  // Cancellation while the real PDF worker is preparing must revoke ownership.
  await page.getByRole("button", { name: "Download PDF" }).click();
  await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
  await expect(
    page.getByRole("heading", { name: "No report available" }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.reportHarness.state())).toMatchObject(
    {
      retained: false,
      activeUrls: 0,
      violations: [],
    },
  );
  expect(
    await page.evaluate(() => ({
      local: localStorage.length,
      session: sessionStorage.length,
    })),
  ).toEqual({ local: 0, session: 0 });
});
