import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

/** With SHOTS=<dir>, saves screenshots for the docs and reviews. */
async function shot(page: Page, name: string): Promise<void> {
  const dir = process.env.SHOTS;
  if (dir) await page.screenshot({ path: join(dir, `${name}.png`) });
}

// The backend's own health endpoint serves as a website to check.
const HEALTH = "http://127.0.0.1:8765/api/v1/health";

test("the setup assistant adds a website and checks it", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/onboarding", { done: false });
  try {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Welcome" })).toBeVisible();
    // The e2e backend sets NEXUS3D_DEMO, so the console shows it as fixed.
    await expect(page.getByText(/Fixed by the server's configuration/)).toBeVisible();
    await shot(page, "setup-1-welcome");
    await page.getByRole("button", { name: "Continue" }).click();

    await expect(page.getByRole("heading", { name: "What should Nexus3d watch?" })).toBeVisible();
    await page.getByLabel("Website address").fill(HEALTH);
    await page.getByRole("button", { name: "Add website" }).click();
    const results = page.getByRole("list", { name: "Check results" });
    await expect(results.getByText("127.0.0.1:8765/api/v1/health")).toBeVisible();
    await expect(results.getByText("healthy")).toBeVisible({ timeout: 20_000 });
    await shot(page, "setup-2-watch");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Skip AI" }).click();

    await expect(page.getByRole("heading", { name: "Ready" })).toBeVisible();
    await expect(page.getByText(/watches 1 website/)).toBeVisible();
    await shot(page, "setup-4-ready");
    await page.getByRole("button", { name: "Open the console" }).click();
    await expect(page.getByRole("button", { name: "Settings" })).toBeVisible();

    await page.getByRole("button", { name: "Settings" }).click();
    const dialog = page.getByRole("dialog", { name: "Settings" });
    await expect(dialog.getByLabel("Address 1", { exact: true })).toHaveValue(HEALTH);
    await dialog.getByRole("button", { name: "Close settings" }).click();
  } finally {
    await apiCall(page, "PUT", "/api/v1/settings/sources", { sources: [] });
    await apiCall(page, "PUT", "/api/v1/settings/onboarding", { done: true });
  }
});
