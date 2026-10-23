import { expect, test } from "@playwright/test";

import { apiCall } from "./helpers";

// Themes (ADR 0018): chosen in the account dialog, applied at once, kept across a
// reload; one screenshot per theme for the report (no pixel comparison).

const THEMES = [
  ["Miniature", "miniature"],
  ["Holo blueprint", "holo"],
  ["Black and white", "mono"],
  ["Neon night", "neon"],
] as const;

test("each theme colours the whole console and stays chosen", async ({ page }, testInfo) => {
  try {
    await page.goto("/");
    await expect(page.getByRole("table", { name: "Resources" }).or(page.getByLabel(/^3D (city|topology)$/))).toBeVisible();
    for (const [label, id] of THEMES) {
      await page.getByRole("button", { name: /^Account of/ }).click();
      const dialog = page.getByRole("dialog", { name: /Account/ });
      await dialog.getByRole("tab", { name: "Appearance" }).click();
      await dialog.getByLabel(new RegExp(`^${label}`)).check();
      await expect(page.locator("html")).toHaveAttribute("data-theme", id);
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
      await page.waitForTimeout(300); // the scene redraws with the theme's colours
      await testInfo.attach(`theme ${id}`, { body: await page.screenshot(), contentType: "image/png" });
    }
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "neon");
  } finally {
    await apiCall(page, "PUT", "/api/v1/account/theme", { theme: null });
  }
});
