import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/browser",
  forbidOnly: true,
  retries: 0,
  // Keep a single run and privacy reporter, with parallel files only in CI.
  workers: process.env.CI ? 2 : 1,
  // "line" shows which tests failed; the privacy reporter fails closed on omissions.
  reporter: [["line"], ["./tests/privacy-reporter.ts"]],
  timeout: 20_000,
  use: {
    baseURL: "http://127.0.0.1:18728",
    channel: "chrome",
    headless: true,
    permissions: ["microphone", "camera"],
    launchOptions: { args: ["--use-fake-device-for-media-stream"] },
    trace: "off",
    video: "off",
    screenshot: "off",
  },
  webServer: {
    command: "npm run dev -- --port 18728 --strictPort --mode media-test",
    url: "http://127.0.0.1:18728/tests/browser/harness.html",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
