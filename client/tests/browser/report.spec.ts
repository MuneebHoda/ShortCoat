import { readFile } from "node:fs/promises";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";
import { expect, test } from "@playwright/test";
import type {} from "./report-harness";

test("validates, renders, exports a full synthetic transcript and clears memory without content I/O", async ({
  page,
}) => {
  const logs: string[] = [];
  const outbound: string[] = [];
  page.on("console", (message) => logs.push(message.text()));
  page.on("request", (request) => {
    if (
      request.method() !== "GET" ||
      request.url().includes("SYNTHETIC_REPORT_PRIVATE")
    )
      outbound.push(request.url());
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/tests/browser/report.html");
  await expect(
    page.getByRole("heading", { name: "Preparing your report" }),
  ).toBeVisible();
  await page.evaluate(() => window.reportHarness.invalid());
  await expect(
    page.getByRole("heading", { name: "Report could not be validated" }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.reportHarness.state().acks)).toBe(0);
  await page.evaluate(() => window.reportHarness.deliver("partial", true));
  await expect(page.getByText(/Partial interview/)).toBeVisible();
  await page.evaluate(() => window.reportHarness.deliver("partial", true));
  await page.getByRole("button", { name: "Download PDF" }).click();
  const link = page.getByRole("link", { name: "Download PDF", exact: true });
  await expect(link).toBeVisible({ timeout: 30000 });
  expect(
    await page.evaluate(() =>
      window.reportHarness.state().events.map((event) => event.type),
    ),
  ).toEqual(["report_viewed"]);
  const pending = page.waitForEvent("download");
  await link.click();
  const download = await pending;
  expect(download.suggestedFilename()).toMatch(
    /^Matchwise-Report-Internal-Medicine-\d{4}-\d{2}-\d{2}\.pdf$/,
  );
  const path = await download.path();
  expect(path).not.toBeNull();
  const bytes = new Uint8Array(await readFile(path!));
  const loading = getDocument({
    data: bytes,
    useSystemFonts: false,
  });
  const document = await loading.promise;
  try {
    expect(document.numPages).toBeGreaterThan(4);
    let text = "";
    for (let i = 1; i <= document.numPages; i++) {
      const content = await (await document.getPage(i)).getTextContent();
      text += content.items
        .map((item) => ("str" in item ? item.str : ""))
        .join(" ");
    }
    expect(text).toContain("Full transcript appendix");
    expect(text).toContain("café λ");
    expect(text).toContain("END_15");
    expect(text).not.toContain("Synthetic label");
  } finally {
    await loading.destroy();
  }
  await expect(page.getByText(/cannot verify a file was saved/)).toBeVisible();
  expect(
    await page.evaluate(
      () => window.document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  expect(
    await page.evaluate(
      () => (window as unknown as Record<string, unknown>).reportLeak,
    ),
  ).toBeUndefined();
  const state = await page.evaluate(() => window.reportHarness.state());
  expect(state.violations).toEqual([]);
  expect(state.events.map((event) => event.type)).toEqual([
    "report_viewed",
    "pdf_downloaded",
  ]);
  expect(state.acks).toBe(2);
  expect(outbound).toEqual([]);
  expect(logs.some((text) => text.includes("SYNTHETIC_REPORT_PRIVATE"))).toBe(
    false,
  );
  await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
  await expect(
    page.getByRole("heading", { name: "No report available" }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.reportHarness.state())).toMatchObject(
    { retained: false, activeUrls: 0 },
  );
});

test("cannot recover report content after reloading the tab", async ({
  page,
}) => {
  await page.goto("/tests/browser/report.html");
  await page.evaluate(() => window.reportHarness.deliver("validation_failed"));
  await expect(page.getByText(/Report validation failed/)).toBeVisible();
  page.on("dialog", (dialog) => void dialog.accept());
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Preparing your report" }),
  ).toBeVisible();
  expect(await page.evaluate(() => window.reportHarness.state().retained)).toBe(
    false,
  );
});
