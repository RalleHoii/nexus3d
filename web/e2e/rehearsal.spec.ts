import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

// What if, rehearsals and scenarios on the own inventory (ADR 0028).

const incidents = (page: Page) => page.getByRole("region", { name: "Open incidents" });

function row(page: Page, name: string) {
  return page
    .getByRole("list", { name: "Resources" })
    .locator("[data-resource-id]")
    .filter({ has: page.getByText(name, { exact: true }) });
}

test.beforeEach(async ({ page }) => {
  await apiCall(page, "POST", "/api/v1/rehearsal/stop");
  await apiCall(page, "DELETE", "/api/v1/simulation/faults");
  await page.goto("/");
  await expect(row(page, "postgres")).toBeVisible();
});

test.afterEach(async ({ page }) => {
  await apiCall(page, "POST", "/api/v1/rehearsal/stop");
  await apiCall(page, "PUT", "/api/v1/scenarios", { scenarios: [] });
});

test("what if postgres fails, then rehearse it and stop", async ({ page }, testInfo) => {
  await row(page, "postgres").click({ button: "right" });
  await page.getByRole("menu", { name: "Actions for postgres" }).getByRole("menuitem", { name: "What if this fails?" }).click();

  const banner = page.getByRole("status", { name: "What if" });
  await expect(banner).toContainText(/If postgres fails, \d+ resources? depends? on it: .*shop-api/);
  await testInfo.attach("what-if", { body: await page.screenshot(), contentType: "image/png" });

  await banner.getByRole("button", { name: "Rehearse this failure" }).click();
  const rehearsal = page.getByRole("status", { name: "Rehearsal" });
  await expect(rehearsal).toContainText("Rehearsal running: postgres down, started by admin");
  // The rehearsal goes through detection like a real failure, marked simulated.
  const card = incidents(page).getByRole("button", { name: /postgres down/ });
  await expect(card).toBeVisible({ timeout: 3_000 });
  await card.click();
  await expect(page.getByRole("complementary", { name: "Incident details" }).getByText(/Simulated incident/)).toBeVisible();

  await rehearsal.getByRole("button", { name: "Stop" }).click();
  await expect(rehearsal).toBeHidden();
  await expect(card).toBeHidden({ timeout: 3_000 });
});

test("a scenario written in the editor plays from the Simulate menu", async ({ page }) => {
  await page.getByRole("button", { name: /^Simulate/ }).click();
  await page.getByRole("button", { name: "Edit scenarios…" }).click();
  const editor = page.getByRole("dialog", { name: "Scenarios" });
  await editor.getByRole("button", { name: "New scenario" }).click();
  await editor.getByRole("textbox", { name: "Title" }).fill("Database chain");
  await editor.getByRole("textbox", { name: "Name" }).fill("db-chain");
  const resource = editor.getByRole("combobox", { name: "Step 1: resource" });
  const postgres = await resource.locator("option").filter({ hasText: /^postgres\b/ }).first().getAttribute("value");
  await resource.selectOption(postgres ?? "");
  await editor.getByRole("button", { name: "Save scenarios" }).click();
  await expect(editor).toBeHidden();

  await page.getByRole("button", { name: /^Simulate/ }).click();
  await page.getByRole("region", { name: "Rehearsals" }).getByRole("button", { name: /Database chain/ }).click();
  await expect(page.getByRole("status", { name: "Rehearsal" })).toContainText("Rehearsal running: Database chain");
  await expect(incidents(page).getByRole("button", { name: /postgres down/ })).toBeVisible({ timeout: 3_000 });
  await expect(page.getByRole("button", { name: "Simulate (1)" })).toBeVisible();
});
