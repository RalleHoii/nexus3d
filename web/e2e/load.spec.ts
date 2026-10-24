import { expect, test } from "@playwright/test";

// Load where a source measures it (ADR 0018): the demo reports fictional load.

test("the detail panel shows the load the demo measures", async ({ page }) => {
  await page.goto("/");
  const row = page
    .getByRole("list", { name: "Resources" })
    .locator("[data-resource-id]")
    .filter({ has: page.getByText("postgres", { exact: true }) });
  await row.click();
  const panel = page.getByRole("complementary", { name: "Resource details" });
  await expect(panel.getByText(/^CPU \d\.\d\d of 8 cores · memory 1\.4 GiB of 4\.0 GiB \(34 %\)$/)).toBeVisible();
  // A host of the demo measures none: no section.
  await page
    .getByRole("list", { name: "Resources" })
    .locator("[data-resource-id]")
    .filter({ has: page.getByText("homeserver", { exact: true }) })
    .click();
  await expect(panel.getByRole("heading", { name: "homeserver" })).toBeVisible();
  await expect(panel.getByText(/^CPU /)).toHaveCount(0);
});
