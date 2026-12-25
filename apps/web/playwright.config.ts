import {defineConfig} from "@playwright/test";

// Browser tests live in tests/ (unit tests in src/ run with Vitest, the full E2E suite in tests/e2e has its own
// config). PROJECTBOARD_BROWSER_MODE=authenticated runs the signed-in check against a running instance instead of
// the smoke test against a local preview.
const authenticated = process.env.PROJECTBOARD_BROWSER_MODE === "authenticated";

export default defineConfig({
  testDir: "tests",
  testIgnore: "e2e/**",
  testMatch: authenticated ? "authenticated.spec.ts" : "smoke.spec.ts",
  use: {locale: "en-US"},
  webServer: authenticated
    ? undefined
    : {
        command: "node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 4173 --strictPort",
        url: "http://127.0.0.1:4173",
        reuseExistingServer: false,
      },
});
