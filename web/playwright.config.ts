import { defineConfig, devices } from "@playwright/test";

// Starts the real server with its worker and database, and the scripted provider that answers in place of a paid API.
const py = process.env.HYB_PYTHON ?? "../.venv/bin/python";
const env = {
  HYB_ENV: "test", HYB_DATABASE_URL: process.env.HYB_E2E_DATABASE_URL ?? "postgresql+asyncpg://hyb:hyb@localhost:5432/hyb_e2e", HYB_SECRET_KEY: "e2e-secret-key-that-is-long-enough-1234",
  HYB_WEB_DIR: "../web/out", HYB_DATA_DIR: "/tmp/hyb-e2e-data", HYB_EMBEDDED_WORKER: "true", HYB_WORKER_CONCURRENCY: "3", HYB_AUTH_RATE_LIMIT_PER_MINUTE: "1000", HYB_RATE_LIMIT_PER_MINUTE: "5000", HYB_LOG_LEVEL: "WARNING",
};
export default defineConfig({
  testDir: "e2e", workers: 1, timeout: 90_000, expect: { timeout: 20_000 }, retries: 0, reporter: "list",
  use: { baseURL: "http://127.0.0.1:8010", trace: "retain-on-failure", locale: "en-US", launchOptions: { executablePath: process.env.HYB_CHROMIUM || undefined } },
  projects: [{ name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } }],
  webServer: [
    { command: `${py} -m devtools.fake_provider --port 9099`, cwd: "../backend", url: "http://127.0.0.1:9099/v1/models", reuseExistingServer: false },
    { command: `${py} -m devtools.reset_db && ${py} -m uvicorn hyb.main:app --port 8010 --log-level warning`, cwd: "../backend", url: "http://127.0.0.1:8010/health/ready", env, reuseExistingServer: false, timeout: 60_000 },
  ],
});
