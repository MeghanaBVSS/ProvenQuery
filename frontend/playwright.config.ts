import { defineConfig } from "@playwright/test";

// Started by scripts/test.sh e2e. One worker, because experiments are measured one at a time.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  outputDir: "test-results",
  use: { baseURL: process.env.E2E_URL ?? "http://127.0.0.1:3000", viewport: { width: 1440, height: 900 }, screenshot: "only-on-failure", trace: "retain-on-failure", launchOptions: { executablePath: process.env.CHROME_PATH || undefined } },
});
