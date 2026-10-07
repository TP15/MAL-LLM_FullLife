import { defineConfig } from "@playwright/test";

// End-to-end click-through of cases/demo (UI spec §13, UI-M8). It expects the API with the offline
// fake LLM and the built UI at E2E_BASE_URL - see frontend/README.md:
//   MALC_LLM_PROVIDER=fake MALC_FAKE_FIXTURES_DIR=cases/demo/fixtures MALC_FRONTEND_DIST=frontend/dist \
//   uv run uvicorn mal_copilot.api.app:app --port 8000
export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8000",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    launchOptions: process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {},
  },
});
