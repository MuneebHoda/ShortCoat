import { afterEach, expect, it, vi } from "vitest";
import type {
  FullConfig,
  FullResult,
  Suite,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";
import PrivacyReporter from "./privacy-reporter";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

it("requires all critical browser suites in CI and names the missing ones", async () => {
  const log = vi.spyOn(console, "log").mockImplementation(() => {});
  vi.stubEnv("CI", "true");
  const reporter = new PrivacyReporter();
  reporter.onBegin(
    {} as FullConfig,
    {
      allTests: () => [{ location: { file: "C:\\x\\report.spec.ts" } }],
    } as unknown as Suite,
  );
  reporter.onTestEnd(
    { expectedStatus: "passed" } as TestCase,
    { status: "passed" } as TestResult,
  );
  expect(await reporter.onEnd({ status: "passed" } as FullResult)).toEqual({
    status: "failed",
  });
  const printed = JSON.stringify(log.mock.calls);
  expect(printed).toContain("privacy.spec.ts");
  expect(printed).toContain("e2e-journey.spec.ts");
  expect(printed).not.toContain("report.spec.ts");
  expect(printed).toContain("camera.spec.ts");
});

it.each(["failed", "skipped", "timedOut", "interrupted"] as const)(
  "fails closed for %s without logging errors",
  async (status) => {
    const log = vi.spyOn(console, "log").mockImplementation(() => {});
    const reporter = new PrivacyReporter();
    reporter.onTestEnd(
      { expectedStatus: "passed" } as TestCase,
      {
        status,
        errors: [{ message: "SYNTHETIC_PRIVATE_CANARY" }],
      } as TestResult,
    );
    expect(await reporter.onEnd({ status: "passed" } as FullResult)).toEqual({
      status: "failed",
    });
    expect(JSON.stringify(log.mock.calls)).not.toContain(
      "SYNTHETIC_PRIVATE_CANARY",
    );
  },
);

it("requires actual passing tests and rejects expected failures", async () => {
  vi.spyOn(console, "log").mockImplementation(() => {});
  const reporter = new PrivacyReporter();
  expect(await reporter.onEnd({ status: "passed" } as FullResult)).toEqual({
    status: "failed",
  });
  reporter.onTestEnd(
    { expectedStatus: "passed" } as TestCase,
    { status: "passed" } as TestResult,
  );
  expect(await reporter.onEnd({ status: "passed" } as FullResult)).toEqual({
    status: "passed",
  });
  reporter.onTestEnd(
    { expectedStatus: "failed" } as TestCase,
    { status: "failed" } as TestResult,
  );
  expect(await reporter.onEnd({ status: "passed" } as FullResult)).toEqual({
    status: "failed",
  });
});
