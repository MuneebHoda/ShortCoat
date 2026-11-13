import type {
  FullConfig,
  FullResult,
  Reporter,
  Suite,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";

const REQUIRED_SPECS = [
  "e2e-journey.spec.ts",
  "access.spec.ts",
  "setup.spec.ts",
  "media.spec.ts",
  "interview.spec.ts",
  "report.spec.ts",
  "privacy.spec.ts",
  "camera.spec.ts",
];

/**
 * Fail-closed privacy gate that runs alongside the standard "line" reporter.
 * Skips, expected failures, interruptions and (under CI) missing critical spec
 * files all fail the run. Failure details are left to the line reporter: all
 * browser fixtures are synthetic, and hiding them makes CI undiagnosable.
 */
export default class PrivacyReporter implements Reporter {
  private passed = 0;
  private failed = 0;
  private readonly missing: string[] = [];

  private readonly requireFullSuite = Boolean(process.env.CI);

  onBegin(_config: FullConfig, suite: Suite) {
    if (!this.requireFullSuite) return;
    const files = new Set(
      suite
        .allTests()
        .map((test) =>
          test.location.file.replaceAll("\\", "/").split("/").at(-1),
        ),
    );
    for (const required of REQUIRED_SPECS)
      if (!files.has(required)) this.missing.push(required);
  }

  printsToStdio() {
    return true;
  }

  onTestEnd(test: TestCase, result: TestResult) {
    if (result.status === "passed" && test.expectedStatus === "passed")
      this.passed++;
    else this.failed++;
  }

  async onEnd(result: FullResult): Promise<{ status: FullResult["status"] }> {
    const status =
      this.failed || this.missing.length || !this.passed
        ? "failed"
        : result.status;
    if (this.missing.length)
      console.log(
        `Browser privacy gate: required spec files not collected: ${this.missing.join(", ")}.`,
      );
    console.log(
      `Browser privacy gate: ${this.passed} passed, ${this.failed} failed, skipped or expected to fail; ${status}.`,
    );
    return { status };
  }
}
