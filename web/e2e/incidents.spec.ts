import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

const incidents = (page: Page) => page.getByRole("region", { name: "Open incidents" });
const timeline = (page: Page) => page.getByRole("region", { name: "Timeline" });

test.beforeEach(async ({ page }) => {
  await apiCall(page, "DELETE", "/api/v1/simulation/faults");
  await page.goto("/");
  await expect(page.getByRole("list", { name: "Resources" }).locator("[data-resource-id]")).toHaveCount(25);
});

test.afterEach(async ({ page }) => {
  await apiCall(page, "DELETE", "/api/v1/simulation/faults");
});

test("a simulated outage appears as an incident without reloading", async ({ page }, testInfo) => {
  await page.getByRole("button", { name: /^Simulate/ }).click();
  await page.getByRole("button", { name: /Database outage/ }).click();
  await page.keyboard.press("Escape");

  // Acceptance criterion (M3): incident and path visible within 3 s, no reload.
  const card = incidents(page).getByRole("button", { name: /postgres down/ });
  await expect(card).toBeVisible({ timeout: 3_000 });
  await expect(page.getByText(/Simulation active: Database outage/)).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Resources" }).locator("[data-resource-id]").filter({ has: page.getByText("postgres", { exact: true }) }),
  ).toContainText("Database");
  // Newest first; earlier specs may have run the same fault. Changes of one moment
  // share a row that opens (homelab test 2026-11-03).
  const change = timeline(page).getByText("postgres: healthy → down").first();
  const together = timeline(page).getByRole("button", { name: /\d+ status changes/, expanded: false }).first();
  await expect(change.or(together)).toBeVisible();
  if (!(await change.isVisible())) await together.click();
  await expect(change).toBeVisible();

  await card.click();
  const panel = page.getByRole("complementary", { name: "Incident details" });
  await expect(panel.getByText("suspected origin", { exact: true })).toBeVisible();
  await expect(panel.getByRole("listitem").filter({ hasText: "suspected origin" })).toContainText(
    "postgres",
  );
  await expect(panel.getByText(/Simulated incident/)).toBeVisible();
  await testInfo.attach("incident", { body: await page.screenshot(), contentType: "image/png" });
});

test("stopping the simulation resolves the incident", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/simulation/faults/certificate-expired");
  await expect(incidents(page).getByRole("button", { name: /certificate down/ })).toBeVisible({
    timeout: 3_000,
  });

  await page.getByRole("button", { name: /^Simulate/ }).click();
  await page.getByRole("button", { name: "Stop all" }).click();

  await expect(incidents(page).getByRole("button", { name: /certificate down/ })).toBeHidden({
    timeout: 3_000,
  });
  await expect(page.getByText(/Simulation active/)).toBeHidden();
  await expect(timeline(page).getByText(/Incident resolved: .*certificate/)).toBeVisible();
});

test.describe("in another time zone", () => {
  test.use({ timezoneId: "Pacific/Auckland" });

  test("the timeline shows local times for UTC events", async ({ page }) => {
    await apiCall(page, "PUT", "/api/v1/simulation/faults/proxy-misrouting");
    const body = (await (await page.request.get("/api/v1/events?limit=20")).json()) as {
      items: { at: string; kind: string }[];
    };
    // The newest the timeline shows: source reads (failed, recovered) are hidden unless
    // asked for, and one can come in at the same moment (CI run 32).
    const at = body.items.find((e) => e.kind !== "sync_failed" && e.kind !== "sync_recovered")?.at;
    if (!at) throw new Error("no events");
    const expected = new Date(at).toLocaleTimeString("en-US", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
      timeZone: "Pacific/Auckland",
    });

    const time = timeline(page).locator(`time[datetime="${at}"]`).first();
    await expect(time).toHaveText(expected, { timeout: 3_000 });
  });
});
