import { expect, test } from "@playwright/test";

// Copies of the database in Settings → Backup: set how often and how many, copy now.

test("database copies are set and made in the console", async ({ page }, testInfo) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("tab", { name: "Backup" }).click();
  const copies = page.getByRole("region", { name: "Copies of the database" });
  await expect(copies.getByText(/nexus3d.*\.db/).first()).toBeVisible();

  await copies.getByLabel("Copy automatically").selectOption("12");
  await copies.getByLabel("Keep the newest").fill("5");
  await copies.getByRole("button", { name: "Save" }).click();
  await expect(copies.getByText("Saved")).toBeVisible();

  await copies.getByRole("button", { name: "Copy now" }).click();
  await expect(copies.getByRole("status")).toContainText("Last copy");
  await testInfo.attach("copies", { body: await page.screenshot(), contentType: "image/png" });

  await expect(
    copies.getByRole("list", { name: "Copies" }).getByText(/^nexus3d-\d{8}T\d{6}Z\.db$/).first(),
  ).toBeVisible();

  // Back to the defaults for the other tests.
  await copies.getByLabel("Copy automatically").selectOption("24");
  await copies.getByLabel("Keep the newest").fill("7");
  await copies.getByRole("button", { name: "Save" }).click();
  await expect(copies.getByText("Saved")).toBeVisible();
});
