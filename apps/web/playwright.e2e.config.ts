import {defineConfig} from "@playwright/test";

// E2E suite (PB-1305) against the Compose stack with compose.e2e.yaml; see docs/TESTING.md.
// The smoke test in tests/ keeps using playwright.config.ts and needs no stack.
export default defineConfig({
  testDir: "tests/e2e",
  globalSetup: "./tests/e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 30_000,
  reporter: process.env.CI ? [["list"], ["html", {open: "never"}]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:18090",
    locale: "nl-BE",
    timezoneId: "Europe/Brussels",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
