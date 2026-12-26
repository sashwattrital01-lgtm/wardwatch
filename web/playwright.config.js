import { defineConfig } from "@playwright/test";
const port = Number(process.env.APP_PORT || 8875);
const baseURL = "http://127.0.0.1:" + port;
export default defineConfig({
  testDir: "./tests",
  timeout: 60000,
  workers: 1,
  use: {
    baseURL,
    viewport: { width: 1440, height: 1050 },
    reducedMotion: "reduce",
    trace: "retain-on-failure",
  },
  webServer: {
    command:
      "uv run --locked uvicorn serve:app --host 127.0.0.1 --port " + port,
    cwd: "..",
    url: baseURL + "/health",
    timeout: 90000,
    reuseExistingServer: false,
  },
});
