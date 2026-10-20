import { tmpdir } from "node:os";
import { join } from "node:path";

import { defineConfig, devices } from "@playwright/test";

import { AUTH_FILE, SETUP_TOKEN } from "./e2e/helpers";

const BACKEND_PORT = 8765;
const WEB_PORT = 5174;
const database = join(tmpdir(), `nexus3d-e2e-${String(process.pid)}.db`);

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1, // all tests share one backend and its simulation state
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: `http://127.0.0.1:${String(WEB_PORT)}`,
    contextOptions: { reducedMotion: "reduce" },
    locale: "en-US",
    trace: "retain-on-failure",
    viewport: { width: 1440, height: 860 },
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    {
      name: "chromium",
      dependencies: ["setup"],
      use: {
        ...devices["Desktop Chrome"],
        storageState: AUTH_FILE,
        viewport: { width: 1440, height: 860 },
        // Software WebGL so the 3D view renders on machines without a GPU (CI).
        launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
      },
    },
  ],
  webServer: [
    {
      command: `uv run uvicorn nexus3d.main:app --host 127.0.0.1 --port ${String(BACKEND_PORT)}`,
      cwd: "../backend",
      env: {
        NEXUS3D_DATABASE_URL: `sqlite:///${database}`,
        NEXUS3D_DEMO: "true",
        NEXUS3D_SETUP_TOKEN: SETUP_TOKEN,
      },
      url: `http://127.0.0.1:${String(BACKEND_PORT)}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `pnpm dev --port ${String(WEB_PORT)} --strictPort`,
      env: { NEXUS3D_BACKEND_URL: `http://127.0.0.1:${String(BACKEND_PORT)}` },
      url: `http://127.0.0.1:${String(WEB_PORT)}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
