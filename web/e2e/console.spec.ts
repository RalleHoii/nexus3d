import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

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

/** Average brightness (0-255) of a 9x9 patch of the rendered page around `point`. */
async function brightness(page: Page, point: { x: number; y: number }): Promise<number> {
  const clip = { x: point.x - 4, y: point.y - 4, width: 9, height: 9 };
  const png = (await page.screenshot({ clip })).toString("base64");
  return page.evaluate(async (data) => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("no 2d context");
    context.drawImage(image, 0, 0);
    const pixels = context.getImageData(0, 0, image.width, image.height).data;
    let sum = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      sum += ((pixels[i] ?? 0) + (pixels[i + 1] ?? 0) + (pixels[i + 2] ?? 0)) / 3;
    }
    return sum / (pixels.length / 4);
  }, png);
}

/** The brightness at `point` once the scene has drawn it: clearly brighter than the
 * background at the canvas' corner. A slow machine (CI's two cores, software WebGL)
 * draws a newly opened view late, and a value read before that is the background. */
async function drawn(page: Page, point: { x: number; y: number }): Promise<number> {
  const box = await page.locator("canvas").first().boundingBox();
  if (!box) throw new Error("no canvas");
  const background = await brightness(page, { x: box.x + 8, y: box.y + 8 });
  let value = 0;
  await expect
    .poll(async () => (value = await brightness(page, point)), { timeout: 15_000 })
    .toBeGreaterThan(background + 15);
  return value;
}

const details = (page: Page) => page.getByRole("complementary", { name: "Resource details" });
const list = (page: Page) => page.getByRole("list", { name: "Resources" });
/** The resources' rows, without their "⋯" buttons. */
const rows = (page: Page) => list(page).locator("[data-resource-id]");
const row = (page: Page, name: string) => rows(page).filter({ has: page.getByText(name, { exact: true }) });

test.beforeEach(async ({ page }) => {
  await apiCall(page, "DELETE", "/api/v1/simulation/faults"); // start from the plain demo
  await page.goto("/");
  await expect(rows(page)).toHaveCount(25);
});

test("selecting a resource in the list shows its details", async ({ page }) => {
  await row(page, "postgres").click();

  await expect(details(page).getByRole("heading", { name: "postgres" })).toBeVisible();
  await expect(details(page).getByText("42 of 200")).toBeVisible();
  await expect(details(page).getByText("used by").first()).toBeVisible();
});

test("selecting a resource in the 3D view shows its details", async ({ page }, testInfo) => {
  await clickIn3d(page, "backup");

  await expect(details(page).getByRole("heading", { name: "backup" })).toBeVisible();
  await expect(details(page).getByText(/26 hours ago/)).toBeVisible();
  await expect(row(page, "backup")).toHaveAttribute(
    "aria-current",
    "true",
  );
  await testInfo.attach("selected", { body: await page.screenshot(), contentType: "image/png" });
});

test("clicking empty space in the 3D view clears the selection", async ({ page }) => {
  await clickIn3d(page, "traefik");
  await expect(details(page)).toBeVisible();

  const canvas = page.getByRole("region", { name: /^(City|Topology)$/ });
  const box = await canvas.boundingBox();
  if (!box) throw new Error("no canvas");
  await page.mouse.click(box.x + 20, box.y + 20);

  await expect(details(page)).toBeHidden();
});

test("filtering dims buildings in the city", async ({ page }) => {
  // backup is degraded: an amber building, bright in every theme but Black and white.
  const id = await resourceId(page, "backup");
  await page.waitForFunction(() => "__nexus3d" in window);
  const point = await page.evaluate(
    (resource) => (window as unknown as { __nexus3d: Probe }).__nexus3d.project(resource),
    id,
  );
  if (!point) throw new Error("backup is not in the city");
  const before = await drawn(page, point);

  await page.getByRole("group", { name: "Filter by status" }).getByRole("button", { name: /Healthy/ }).click();
  await expect(page.getByText("22 of 25 resources")).toBeVisible();

  await expect.poll(() => brightness(page, point)).toBeLessThan(before * 0.6);
});

test("status and type filters narrow the list", async ({ page }) => {
  await page.getByRole("group", { name: "Filter by status" }).getByRole("button", { name: /Degraded/ }).click();
  await expect(rows(page)).toHaveCount(1);
  await expect(page.getByText("1 of 25 resources")).toBeVisible();

  await page.getByRole("group", { name: "Filter by status" }).getByRole("button", { name: /Degraded/ }).click();
  await page.getByRole("group", { name: "Filter by type" }).getByRole("button", { name: "Host" }).click();
  await expect(rows(page)).toHaveCount(4);
});

test("stale data is shown as unknown", async ({ page }) => {
  const grafana = row(page, "grafana");
  await expect(grafana).toContainText("stale");
  await grafana.click();
  await expect(details(page).getByText(/last reported healthy/)).toBeVisible();
});

test("the list view works without the 3D canvas", async ({ page }) => {
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "List" }).click();

  await expect(page.locator("canvas")).toHaveCount(0);
  // The list view is the inventory table.
  await page.getByRole("table", { name: "Resources" }).getByRole("button", { name: "redis", exact: true }).click();
  await expect(details(page).getByRole("heading", { name: "redis" })).toBeVisible();
});

test("filtering dims resources in the 3D view", async ({ page }) => {
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "Topology" }).click();
  const id = await resourceId(page, "app-vps");
  await page.waitForFunction(() => "__nexus3d" in window);
  const point = await page.evaluate(
    (resource) => (window as unknown as { __nexus3d: Probe }).__nexus3d.project(resource),
    id,
  );
  if (!point) throw new Error("app-vps is not in the scene");
  const before = await drawn(page, point);

  await page
    .getByRole("group", { name: "Filter by status" })
    .getByRole("button", { name: /Degraded/ })
    .click();
  await expect(rows(page)).toHaveCount(1);

  await expect.poll(() => brightness(page, point)).toBeLessThan(before * 0.6);
});

test("renders without console errors", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.reload();
  await page.waitForFunction(() => "__nexus3d" in window);
  await clickIn3d(page, "postgres");
  await expect(details(page)).toBeVisible();

  // React StrictMode in dev is fine; real errors are not.
  expect(errors).toEqual([]);
  await testInfo.attach("overview", { body: await page.screenshot(), contentType: "image/png" });
});
