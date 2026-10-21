import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

// Changing single resources from the views (M7c, docs/phase-1/03-bedienung.md).

interface Probe {
  project(id: string): { x: number; y: number } | null;
}

type Topology = { resources: { id: string; name: string; status: string }[] };

/** With SHOTS=<dir>, saves screenshots for the docs and reviews. */
async function shot(page: Page, name: string): Promise<void> {
  const dir = process.env.SHOTS;
  if (dir) await page.screenshot({ path: join(dir, `${name}.png`) });
}

async function resourceId(page: Page, name: string): Promise<string | undefined> {
  const topology = (await (await page.request.get("/api/v1/topology")).json()) as Topology;
  return topology.resources.find((r) => r.name === name)?.id;
}

function toast(page: Page, text: string) {
  return page.getByRole("region", { name: "Notifications" }).getByRole("listitem").filter({ hasText: text });
}

function row(page: Page, name: string) {
  return page
    .getByRole("list", { name: "Resources" })
    .locator("[data-resource-id]")
    .filter({ has: page.getByText(name, { exact: true }) });
}

test.afterEach(async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/sources", { sources: [] });
});

test("a website and a device are added in three clicks or less, and selected", async ({ page }) => {
  await page.goto("/");
  await expect(row(page, "postgres")).toBeVisible();

  // Website: "+ Add" (1), type the address, "Add website" (2).
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const add = page.getByRole("dialog", { name: "Add" });
  await expect(add.getByRole("tab", { name: /Website/ })).toHaveAttribute("aria-selected", "true");
  await add.getByLabel("URL").fill("http://127.0.0.1:8765/api/v1/health");
  await shot(page, "add-website");
  await add.getByRole("button", { name: "Add website" }).click();
  await expect(add).toBeHidden();
  await expect(toast(page, "Added 127.0.0.1:8765/api/v1/health")).toBeVisible();
  const details = page.getByRole("complementary", { name: "Resource details" });
  await expect(details.getByRole("heading", { name: "127.0.0.1:8765/api/v1/health" })).toBeVisible({ timeout: 20_000 });

  // Device: "+ Add" (1), "Device or service" (2), name and address, "Add" (3).
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await add.getByRole("tab", { name: /Device or service/ }).click();
  await add.getByLabel("Name").fill("gateway");
  await add.getByLabel("Address").fill("127.0.0.1:8765");
  await expect(add.getByText(/connecting to port 8765/)).toBeVisible();
  await shot(page, "add-device");
  await add.getByRole("button", { name: "Add", exact: true }).click();
  await expect(details.getByRole("heading", { name: "gateway" })).toBeVisible({ timeout: 20_000 });
  await expect(details.getByText("Healthy", { exact: true }).first()).toBeVisible({ timeout: 20_000 });
  await shot(page, "added-selected");
});

test("a device is deleted by right click and comes back with Undo", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/sources", {
    sources: [{ kind: "manual", name: "inventory", resources: [{ name: "storage-box", type: "host" }, { name: "core-switch", type: "device" }] }],
  });
  await page.goto("/");
  await expect(row(page, "storage-box")).toBeVisible({ timeout: 20_000 });

  await row(page, "storage-box").click({ button: "right" });
  const menu = page.getByRole("menu", { name: "Actions for storage-box" });
  await expect(menu.getByRole("menuitem", { name: "Investigate" })).toBeFocused();
  await shot(page, "context-menu");
  await menu.getByRole("menuitem", { name: "Delete" }).click();
  await expect(row(page, "storage-box")).toBeHidden();
  const deleted = toast(page, "Deleted storage-box");
  await expect(deleted).toBeVisible();
  await shot(page, "deleted-undo");
  await deleted.getByRole("button", { name: /Undo/ }).click();
  await expect(row(page, "storage-box")).toBeVisible();
  await expect(toast(page, "Restored storage-box")).toBeVisible();

  // The keyboard way: select, Delete, Ctrl+Z.
  await row(page, "core-switch").click();
  await page.keyboard.press("Delete");
  await expect(row(page, "core-switch")).toBeHidden();
  await page.keyboard.press("Control+z");
  await expect(row(page, "core-switch")).toBeVisible();
  await expect
    .poll(async () => (await resourceId(page, "core-switch")) !== undefined, { timeout: 20_000 })
    .toBe(true);
});

test("what the console cannot change says why, and the 3D view has the same menus", async ({ page }) => {
  await page.goto("/");
  await row(page, "postgres").click({ button: "right" });
  const menu = page.getByRole("menu", { name: "Actions for postgres" });
  await expect(menu.getByRole("menuitem", { name: "Delete" })).toHaveAttribute("aria-disabled", "true");
  await expect(menu.getByText(/Part of the demo/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(row(page, "postgres")).toBeFocused();

  const id = await resourceId(page, "postgres");
  await page.waitForFunction(() => "__nexus3d" in window);
  const point = await page.evaluate(
    (resource) => (window as unknown as { __nexus3d: Probe }).__nexus3d.project(resource),
    id ?? "",
  );
  if (!point) throw new Error("postgres is not in the scene");
  await page.mouse.click(point.x, point.y, { button: "right" });
  await expect(page.getByRole("menu", { name: "Actions for postgres" })).toBeVisible();
  await shot(page, "context-menu-3d");
  await page.keyboard.press("Escape");

  // A right-button drag pans the view and opens no menu.
  await page.mouse.move(point.x + 120, point.y + 60);
  await page.mouse.down({ button: "right" });
  await page.mouse.move(point.x + 220, point.y + 120, { steps: 5 });
  await page.mouse.up({ button: "right" });
  await expect(page.getByRole("menu")).toBeHidden();
});

test("the command palette finds resources and actions", async ({ page }) => {
  await page.goto("/");
  await expect(row(page, "postgres")).toBeVisible();

  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  const search = palette.getByRole("combobox");
  await expect(search).toBeFocused();
  await search.fill("postg");
  await shot(page, "palette");
  await page.keyboard.press("Enter");
  await expect(palette).toBeHidden();
  const details = page.getByRole("complementary", { name: "Resource details" });
  await expect(details.getByRole("heading", { name: "postgres" })).toBeVisible();

  await page.keyboard.press("Control+k");
  await search.fill("add device");
  await page.keyboard.press("Enter");
  const add = page.getByRole("dialog", { name: "Add" });
  await expect(add.getByRole("tab", { name: /Device or service/ })).toHaveAttribute("aria-selected", "true");
  await expect(add.getByLabel("Name")).toBeFocused();
  await page.keyboard.press("Escape");

  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
  await shot(page, "shortcuts");
});

test("a device is edited in the detail panel and keeps its dependencies when renamed", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/sources", {
    sources: [{ kind: "manual", name: "inventory", resources: [{ name: "edge-router", type: "device" }, { name: "media-box", type: "host", depends_on: ["edge-router"] }] }],
  });
  await page.goto("/");
  await row(page, "edge-router").click();
  const details = page.getByRole("complementary", { name: "Resource details" });
  await details.getByRole("button", { name: "Edit" }).click();
  const form = details.getByRole("form", { name: "Edit edge-router" });
  await form.getByLabel("Name").fill("gateway");
  await shot(page, "edit-in-panel");
  await form.getByRole("button", { name: "Save" }).click();
  await expect(details.getByRole("heading", { name: "gateway" })).toBeVisible({ timeout: 20_000 });

  await row(page, "media-box").click();
  // The link to the renamed dependency (not the button that removes it).
  await expect(details.getByRole("button", { name: /^(?!Remove).*gateway/ })).toBeVisible({ timeout: 20_000 });
});
