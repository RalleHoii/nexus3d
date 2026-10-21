import { expect, test as setup } from "@playwright/test";

import { ADMIN, apiCall, AUTH_FILE, SETUP_TOKEN } from "./helpers";

setup("create the admin account and sign in", async ({ page }) => {
  const session = (await (await page.request.get("/api/v1/auth/session")).json()) as {
    setup_required: boolean;
  };
  const response = session.setup_required
    ? await page.request.post("/api/v1/auth/setup", { data: { token: SETUP_TOKEN, ...ADMIN } })
    : await page.request.post("/api/v1/auth/login", { data: ADMIN });
  expect(response.ok()).toBe(true);
  // The setup assistant has its own test (setup.spec.ts); the others start in the console.
  await apiCall(page, "PUT", "/api/v1/settings/onboarding", { done: true });
  await page.context().storageState({ path: AUTH_FILE });
});
