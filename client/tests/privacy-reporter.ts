import type {
  FullConfig,
  FullResult,
  Reporter,
  Suite,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";

/** Fixed outcomes only: assertion errors, attachments and stdout can contain content. */
export default class PrivacyReporter implements Reporter {
  private passed = 0;
  private failed = 0;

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
    for (const required of [
      "access.spec.ts",
      "setup.spec.ts",
      "media.spec.ts",
      "interview.spec.ts",
      "report.spec.ts",
      "privacy.spec.ts",
    ])
      if (!files.has(required)) this.failed++;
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
    const status = this.failed || !this.passed ? "failed" : result.status;
    console.log(
      `Browser privacy gate: ${this.passed} passed, ${this.failed} failed or omitted; ${status}.`,
    );
    return { status };
  }
}
