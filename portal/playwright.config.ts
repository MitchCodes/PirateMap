import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL: process.env.PORTAL_URL || "http://127.0.0.1:3184",
    screenshot: "only-on-failure",
  },
  workers: 1,
  webServer: process.env.PORTAL_START_SERVER
    ? {
        command:
          "python -m uvicorn tests.portal_server:app --host 127.0.0.1 --port 3184",
        cwd: "..",
        url: "http://127.0.0.1:3184",
        reuseExistingServer: false,
      }
    : undefined,
});
