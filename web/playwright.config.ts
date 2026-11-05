import { tmpdir } from "node:os";
import { join } from "node:path";

import { defineConfig, devices } from "@playwright/test";

import { AUTH_FILE, SETUP_TOKEN, SINK } from "./e2e/helpers";

const BACKEND_PORT = 8765;
const WEB_PORT = 5174;
const database = join(tmpdir(), `nexus3d-e2e-${String(process.pid)}.db`);

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1, // all tests share one backend and its simulation state
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  // GitHub's runners (2 cores, software WebGL) take two to three times as long as a
  // workstation: tests that pass there in 25 s ran out of the default 30 s. The budget
  // per test, not any check inside it (those keep their own limits, e.g. 3 s for an
  // incident to appear).
  timeout: process.env.CI ? 60_000 : 30_000,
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
      // Receives the alerts' e-mails and webhook calls (e2e/alerts.spec.ts).
      command: `uv run python -m tests.smtp_sink --smtp-port ${String(SINK.smtp)} --http-port ${String(SINK.http)} --webhook-port ${String(SINK.webhook)}`,
      cwd: "../backend",
      url: `http://127.0.0.1:${String(SINK.http)}/messages`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `uv run uvicorn nexus3d.main:app --host 127.0.0.1 --port ${String(BACKEND_PORT)} --ws-max-size 4194304`,
      cwd: "../backend",
      env: {
        NEXUS3D_DATABASE_URL: `sqlite:///${database}`,
        NEXUS3D_DEMO: "true",
        NEXUS3D_SETUP_TOKEN: SETUP_TOKEN,
        // The test sinks (mail, webhooks, a model) and the checked sites run on this
        // machine; the egress rules refuse it by default (finding 1 of 2026-11-05).
        NEXUS3D_EGRESS_LOOPBACK: "true",
        // Alerts: evaluated every second; a Slack-compatible webhook on this machine.
        NEXUS3D_ALERT_INTERVAL_SECONDS: "1",
        NEXUS3D_ALERT_WEBHOOK_HOSTS: JSON.stringify([`127.0.0.1:${String(SINK.webhook)}`]),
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
