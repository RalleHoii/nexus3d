import { expect, test } from "@playwright/test";

import { apiCall } from "./helpers";

// The backend's own health endpoint serves as a website to check.
const HEALTH = "http://127.0.0.1:8765/api/v1/health";

test("the setup assistant adds a website and checks it", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/onboarding", { done: false });
  try {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Welcome" })).toBeVisible();
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: "Demo" })).toBeVisible();
    // The e2e backend sets NEXUS3D_DEMO, so the console shows it as fixed.
    await expect(page.getByText(/Fixed by the server's configuration/)).toBeVisible();
    await page.getByRole("button", { name: "Next" }).click();

    await expect(page.getByRole("heading", { name: "Websites and services" })).toBeVisible();
    await page.getByLabel("Address 1", { exact: true }).fill(HEALTH);
    await page.getByRole("button", { name: "Save and check" }).click();
    const results = page.getByRole("list", { name: "Check results" });
    await expect(results.getByText("127.0.0.1:8765/api/v1/health")).toBeVisible();
    await expect(results.getByText("healthy")).toBeVisible({ timeout: 20_000 });

    await page.getByRole("button", { name: "Skip setup" }).click();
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
