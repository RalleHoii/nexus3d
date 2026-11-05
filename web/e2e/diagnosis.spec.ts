import { expect, test } from "@playwright/test";

import { apiCall } from "./helpers";

test.beforeEach(async ({ page }) => {
  await apiCall(page, "DELETE", "/api/v1/simulation/faults");
  await page.goto("/");
  await expect(page.getByRole("list", { name: "Resources" }).locator("[data-resource-id]")).toHaveCount(25);
});

test.afterEach(async ({ page }) => {
  await apiCall(page, "DELETE", "/api/v1/simulation/faults");
});

test("investigating an incident names the cause with cited evidence", async ({
  page,
}, testInfo) => {
  // The investigation, not the 3D view: in the list view the page is not still busy
  // with the city's first drawing (buildings rising) when the fault starts, which under
  // software rendering took longer than the 3 s below (the incidents spec covers the
  // city).
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "List" }).click();
  await apiCall(page, "PUT", "/api/v1/simulation/faults/database-outage");
  // Visible within 3 s (M3); the click then waits for the page to take it.
  const card = page.getByRole("region", { name: "Open incidents" }).getByRole("button", { name: /postgres down/ });
  await expect(card).toBeVisible({ timeout: 3_000 });
  await card.click();
  const incident = page.getByRole("complementary", { name: "Incident details" });
  // Without an AI provider configured, nothing leaves the server, and the UI says so.
  await expect(incident.getByText(/no data leaves this server/)).toBeVisible();
  await incident.getByRole("button", { name: "Investigate this incident" }).click();

  const panel = page.getByRole("complementary", { name: "Investigation" });
  await expect(panel.getByText(/^(Cause identified|Probable cause)$/)).toBeVisible({
    timeout: 10_000,
  });
  await expect(panel.getByText("Rule-based report")).toBeVisible();
  const causes = panel.locator("section").filter({ has: page.getByRole("heading", { name: "Causes" }) });
  await expect(causes.getByRole("listitem").first()).toContainText("postgres");
  await testInfo.attach("investigation", { body: await page.screenshot(), contentType: "image/png" });

  await causes.getByRole("button", { name: /read_logs · postgres/ }).first().click();
  const dialog = page.getByRole("dialog", { name: "Evidence read_logs" });
  await expect(dialog).toContainText("PANIC");
  await testInfo.attach("evidence", { body: await page.screenshot(), contentType: "image/png" });
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(panel).toBeVisible();

  // Every check of the run is in the audit log.
  await page.getByRole("button", { name: "Audit", exact: true }).click();
  const log = page.getByRole("region", { name: "Audit log" });
  await expect(log.getByRole("cell", { name: "tool_call" }).first()).toBeVisible();
  await expect(log.getByRole("cell", { name: "diagnosis_started" }).first()).toBeVisible();
  await testInfo.attach("audit", { body: await page.screenshot(), contentType: "image/png" });
});

test("investigating a healthy resource finds no failure", async ({ page }) => {
  await page.getByRole("list", { name: "Resources" }).locator("[data-resource-id]").filter({ has: page.getByText("prometheus", { exact: true }) }).click();
  await page
    .getByRole("complementary", { name: "Resource details" })
    .getByRole("button", { name: "Investigate this resource" })
    .click();

  const panel = page.getByRole("complementary", { name: "Investigation" });
  await expect(panel.getByText("Inconclusive", { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(panel).toContainText(/No failure/i);
});
