import { expect, type Page, test } from "@playwright/test";

interface Probe {
  project(id: string): { x: number; y: number } | null;
}

async function resourceId(page: Page, name: string): Promise<string> {
  const topology = (await (await page.request.get("/api/v1/topology")).json()) as {
    resources: { id: string; name: string }[];
  };
  const match = topology.resources.find((r) => r.name === name);
  if (!match) throw new Error(`no resource ${name}`);
  return match.id;
}

async function clickIn3d(page: Page, name: string): Promise<void> {
  const id = await resourceId(page, name);
  await page.waitForFunction(() => "__nexus3d" in window);
  const point = await page.evaluate(
    (resource) => (window as unknown as { __nexus3d: Probe }).__nexus3d.project(resource),
    id,
  );
  if (!point) throw new Error(`${name} is not in the scene`);
  await page.mouse.click(point.x, point.y);
}

const details = (page: Page) => page.getByRole("complementary", { name: "Resource details" });
const list = (page: Page) => page.getByRole("list", { name: "Resources" });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(list(page).getByRole("button")).toHaveCount(25);
});

test("selecting a resource in the list shows its details", async ({ page }) => {
  await list(page).getByRole("button", { name: /postgres/ }).click();

  await expect(details(page).getByRole("heading", { name: "postgres" })).toBeVisible();
  await expect(details(page).getByText("42 of 200")).toBeVisible();
  await expect(details(page).getByText("used by").first()).toBeVisible();
});

test("selecting a resource in the 3D view shows its details", async ({ page }, testInfo) => {
  await clickIn3d(page, "backup");

  await expect(details(page).getByRole("heading", { name: "backup" })).toBeVisible();
  await expect(details(page).getByText(/26 hours ago/)).toBeVisible();
  await expect(list(page).getByRole("button", { name: /backup/ })).toHaveAttribute(
    "aria-current",
    "true",
  );
  await testInfo.attach("selected", { body: await page.screenshot(), contentType: "image/png" });
});

test("clicking empty space in the 3D view clears the selection", async ({ page }) => {
  await clickIn3d(page, "traefik");
  await expect(details(page)).toBeVisible();

  const canvas = page.getByRole("main", { name: "Topology" });
  const box = await canvas.boundingBox();
  if (!box) throw new Error("no canvas");
  await page.mouse.click(box.x + 20, box.y + 20);

  await expect(details(page)).toBeHidden();
});

test("status and type filters narrow the list", async ({ page }) => {
  await page.getByRole("group", { name: "Filter by status" }).getByRole("button", { name: /Degraded/ }).click();
  await expect(list(page).getByRole("button")).toHaveCount(1);
  await expect(page.getByText("1 of 25 resources")).toBeVisible();

  await page.getByRole("group", { name: "Filter by status" }).getByRole("button", { name: /Degraded/ }).click();
  await page.getByRole("group", { name: "Filter by type" }).getByRole("button", { name: "Host" }).click();
  await expect(list(page).getByRole("button")).toHaveCount(4);
});

test("stale data is shown as unknown", async ({ page }) => {
  const grafana = list(page).getByRole("button", { name: /grafana/ });
  await expect(grafana).toContainText("stale");
  await grafana.click();
  await expect(details(page).getByText(/last reported healthy/)).toBeVisible();
});

test("the list view works without the 3D canvas", async ({ page }) => {
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "List" }).click();

  await expect(page.locator("canvas")).toHaveCount(0);
  await list(page).getByRole("button", { name: /redis/ }).click();
  await expect(details(page).getByRole("heading", { name: "redis" })).toBeVisible();
});

test("overview screenshot", async ({ page }, testInfo) => {
  await page.waitForFunction(() => "__nexus3d" in window);
  await page.waitForTimeout(500);
  await testInfo.attach("overview", { body: await page.screenshot(), contentType: "image/png" });
});
