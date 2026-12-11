import { defineConfig } from "@playwright/test";

const authenticated = process.env.PROJECTBOARD_BROWSER_MODE === "authenticated";

export default defineConfig({
  testDir: "./tests",
  testMatch: authenticated ? "authenticated.spec.ts" : "smoke.spec.ts",
  webServer: authenticated ? undefined : {
    command: "node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 4173 --strictPort",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: false,
  },
});
