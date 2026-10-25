import { expect, test } from "@playwright/test";

// The console on a phone (product review): one column that scrolls, panels over the
// whole screen, nothing wider than the screen.

test.use({ viewport: { width: 390, height: 844 } });

test("the console fits a phone and a link opens a resource", async ({ page }, testInfo) => {
  await page.goto("/");
  const inventory = page.getByRole("region", { name: "Inventory" });
  await expect(inventory).toBeVisible();
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide).toBeLessThanOrEqual(1);
  await page.screenshot({ path: testInfo.outputPath("phone-console.png") });

  const topology = (await (await page.request.get("/api/v1/topology")).json()) as {
    resources: { id: string; name: string }[];
  };
  const postgres = topology.resources.find((r) => r.name === "postgres");
  expect(postgres).toBeDefined();
  await page.goto(`/#/resource/${postgres?.id ?? ""}`);
  const details = page.getByRole("complementary", { name: "Resource details" });
  await expect(details).toBeVisible();
  await expect(details.getByRole("heading", { name: "postgres" })).toBeVisible();
  const box = await details.boundingBox();
  expect(box?.width).toBeGreaterThan(380); // the whole screen, not a column off its edge
  await page.screenshot({ path: testInfo.outputPath("phone-details.png") });
  await page.keyboard.press("Escape");
  await expect(details).toBeHidden();
  expect(new URL(page.url()).hash).toBe("");
});
