import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

// Modelling by hand (phase 2a, ADR 0017): templates, connecting, zones, the table.

interface Probe {
  project(id: string): { x: number; y: number } | null;
}

interface Topology {
  resources: { id: string; name: string; zone: string | null; tags: string[] }[];
  relations: { from_id: string; to_id: string; type: string }[];
}

interface Zone {
  name: string;
  declared: boolean;
}

/** With SHOTS=<dir>, saves screenshots for the docs and reviews. */
async function shot(page: Page, name: string): Promise<void> {
  const dir = process.env.SHOTS;
  if (dir) await page.screenshot({ path: join(dir, `${name}.png`) });
}

async function topology(page: Page): Promise<Topology> {
  return (await (await page.request.get("/api/v1/topology")).json()) as Topology;
}

/** Edges between the named resources, as "from type to". */
async function edges(page: Page, names: readonly string[]): Promise<string[]> {
  const t = await topology(page);
  const name = new Map(t.resources.map((r) => [r.id, r.name]));
  return t.relations
    .map((e) => `${name.get(e.from_id) ?? "?"} ${e.type} ${name.get(e.to_id) ?? "?"}`)
    .filter((e) => names.some((n) => e.startsWith(`${n} `)))
    .sort();
}

function toast(page: Page, text: string | RegExp) {
  return page.getByRole("region", { name: "Notifications" }).getByRole("listitem").filter({ hasText: text });
}

function row(page: Page, name: string) {
  return page
    .getByRole("list", { name: "Resources" })
    .locator("[data-resource-id]")
    .filter({ has: page.getByText(name, { exact: true }) });
}

async function screenPoint(page: Page, name: string): Promise<{ x: number; y: number }> {
  const id = (await topology(page)).resources.find((r) => r.name === name)?.id;
  if (!id) throw new Error(`no resource ${name}`);
  const point = await page.evaluate((target) => {
    const probe = (window as unknown as { __nexus3d?: Probe }).__nexus3d;
    return probe?.project(target) ?? null;
  }, id);
  if (!point) throw new Error(`${name} is not in the 3D view`);
  return point;
}

test.afterEach(async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/sources", { sources: [] });
  const zones = (await (await page.request.get("/api/v1/zones")).json()) as Zone[];
  for (const z of zones.filter((x) => x.declared)) {
    await apiCall(page, "DELETE", `/api/v1/zones?${new URLSearchParams({ name: z.name }).toString()}`);
  }
});

test("a host with three containers and a router with two switches, with the mouse", async ({ page }) => {
  await page.goto("/");
  await expect(row(page, "postgres")).toBeVisible();
  const add = page.getByRole("dialog", { name: "Add" });

  // Template: "+ Add", "From a template", "Docker host with containers", zone, "Add 4".
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await add.getByRole("tab", { name: /From a template/ }).click();
  await add.getByRole("button", { name: /Docker host with containers/ }).click();
  await add.getByLabel("Zone").fill("rack-1");
  await shot(page, "template-docker");
  await add.getByRole("button", { name: "Add 4" }).click();
  await expect(add).toBeHidden();
  await expect(toast(page, "Added 4")).toBeVisible();

  // Router with two switches (and one access point, connected later by hand).
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await add.getByRole("tab", { name: /From a template/ }).click();
  await add.getByRole("button", { name: /Router, switches and access points/ }).click();
  await add.getByLabel("Number of switches").fill("2");
  await add.getByLabel("Number of access points").fill("1");
  await add.getByLabel("Zone").fill("rack-1");
  await shot(page, "template-network");
  await add.getByRole("button", { name: "Add 4" }).click();
  await expect(add).toBeHidden();

  await expect(row(page, "switch-2")).toBeVisible({ timeout: 20_000 });
  await expect
    .poll(() => edges(page, ["container-1", "container-2", "container-3", "switch-1", "switch-2", "ap-1"]), {
      timeout: 20_000,
    })
    .toEqual([
      "ap-1 connects_to switch-1",
      "container-1 runs_on docker-host",
      "container-2 runs_on docker-host",
      "container-3 runs_on docker-host",
      "switch-1 connects_to router",
      "switch-2 connects_to router",
    ]);

  // Connect from the context menu, then click the other end in the list.
  await row(page, "ap-1").click({ button: "right" });
  await page.getByRole("menu", { name: "Actions for ap-1" }).getByRole("menuitem", { name: /Connect/ }).click();
  await expect(page.getByRole("status").filter({ hasText: "Connect ap-1 to" })).toBeVisible();
  await shot(page, "connect-pick");
  await row(page, "switch-2").click();
  const dialog = page.getByRole("dialog", { name: "Connect" });
  await expect(dialog.getByRole("radio", { name: /ap-1 connected to switch-2/ })).toBeChecked();
  await shot(page, "connect-dialog");
  await dialog.getByRole("button", { name: "Connect" }).click();
  await expect(toast(page, "Connected: ap-1 connected to switch-2")).toBeVisible();

  // Drag in 3D from the Docker host onto a switch; the new zone is brought into view first.
  await expect.poll(() => page.evaluate(() => "__nexus3d" in window)).toBe(true);
  await page.getByRole("button", { name: "Fit view" }).click();
  await page.waitForTimeout(300);
  await expect.poll(async () => (await screenPoint(page, "docker-host")).x).toBeGreaterThan(0);
  const from = await screenPoint(page, "docker-host");
  const to = await screenPoint(page, "switch-1");
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move((from.x + to.x) / 2, (from.y + to.y) / 2, { steps: 5 });
  await page.mouse.move(to.x, to.y, { steps: 5 });
  await shot(page, "connect-drag");
  await page.mouse.up();
  await expect(dialog.getByRole("radio", { name: /docker-host connected to switch-1/ })).toBeChecked();
  await dialog.getByRole("button", { name: "Connect" }).click();

  await expect
    .poll(() => edges(page, ["ap-1", "docker-host"]), { timeout: 20_000 })
    .toEqual(["ap-1 connects_to switch-1", "ap-1 connects_to switch-2", "docker-host connects_to switch-1"]);
  await shot(page, "connected-3d");
});

test("the same with the keyboard only", async ({ page }) => {
  await page.goto("/");
  await expect(row(page, "postgres")).toBeVisible();
  const add = page.getByRole("dialog", { name: "Add" });
  const palette = page.getByRole("combobox", { name: "Search resources and actions" });

  // Ctrl+K, "template docker", Enter: the form opens on the first name; Enter adds.
  await page.keyboard.press("Control+k");
  await palette.fill("template docker");
  await page.keyboard.press("Enter");
  await expect(add.getByLabel("Host 1 name")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(add).toBeHidden();
  await expect(toast(page, "Added 4")).toBeVisible();

  // The router template: Tab to the numbers, type them, Enter.
  await page.keyboard.press("Control+k");
  await palette.fill("template router");
  await page.keyboard.press("Enter");
  await expect(add.getByLabel("Router 1 name")).toBeFocused();
  await page.keyboard.press("Tab"); // its address
  await page.keyboard.press("Tab");
  await expect(add.getByLabel("Number of switches")).toBeFocused();
  await page.keyboard.press("Control+a");
  await page.keyboard.type("2");
  for (let i = 0; i < 5; i += 1) await page.keyboard.press("Tab"); // two switches, name and address
  await expect(add.getByLabel("Number of access points")).toBeFocused();
  await page.keyboard.press("Control+a");
  await page.keyboard.type("0");
  await page.keyboard.press("Enter");
  await expect(add).toBeHidden();

  await expect
    .poll(() => edges(page, ["container-1", "container-2", "container-3", "switch-1", "switch-2"]), { timeout: 20_000 })
    .toEqual([
      "container-1 runs_on docker-host",
      "container-2 runs_on docker-host",
      "container-3 runs_on docker-host",
      "switch-1 connects_to router",
      "switch-2 connects_to router",
    ]);

  // Select the Docker host from the palette, then "Connect docker-host to switch-2".
  await expect(row(page, "docker-host")).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press("Control+k");
  await palette.fill("docker-host");
  await expect(page.getByRole("option", { name: /^docker-host/ }).first()).toBeVisible();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Control+k");
  await palette.fill("connect docker-host to switch-2");
  // The entries to connect follow the selection: wait until they are listed.
  await expect(page.getByRole("option", { name: /Connect docker-host to switch-2/ })).toBeVisible();
  await shot(page, "connect-palette");
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Connect" });
  await expect(dialog.getByRole("radio", { name: /docker-host connected to switch-2/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();
  await expect(toast(page, "Connected: docker-host connected to switch-2")).toBeVisible();

  // C on the focused row, then Enter on the other end's row.
  await row(page, "container-1").focus();
  await page.keyboard.press("c");
  await expect(page.getByRole("status").filter({ hasText: "Connect container-1 to" })).toBeVisible();
  await row(page, "router").focus();
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("radio", { name: /container-1 depends on router/ })).toBeFocused();
  await page.keyboard.press("ArrowUp"); // back to "member of", then "connected to"
  await page.keyboard.press("ArrowUp");
  await expect(dialog.getByRole("radio", { name: /container-1 connected to router/ })).toBeChecked();
  await page.keyboard.press("Enter");
  await expect
    .poll(() => edges(page, ["docker-host", "container-1"]), { timeout: 20_000 })
    .toEqual(["container-1 connects_to router", "container-1 runs_on docker-host", "docker-host connects_to switch-2"]);
});

test("a zone is renamed without breaking references", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/sources", {
    sources: [
      {
        kind: "manual",
        name: "inventory",
        resources: [
          { name: "pve", type: "host", zone: "lab" },
          { name: "vm-1", type: "vm", zone: "lab", runs_on: "pve" },
        ],
      },
      { kind: "manual", name: "office", zone: "lab", resources: [{ name: "nas", type: "host", connects_to: ["inventory/pve"] }] },
    ],
  });
  await page.goto("/");
  await expect(row(page, "vm-1")).toBeVisible({ timeout: 20_000 });

  // Ctrl+K "zone lab", Enter: the zone dialog.
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox", { name: "Search resources and actions" }).fill("zone lab");
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Zone lab" });
  await dialog.getByLabel("Zone name").fill("basement");
  await dialog.getByRole("radio", { name: "teal" }).click();
  await expect(dialog.getByText(/Renames the zone everywhere/)).toBeVisible();
  await shot(page, "zone-rename");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(toast(page, /Zone lab is now basement \(3 changed\)/)).toBeVisible();

  await expect
    .poll(async () => (await topology(page)).resources.filter((r) => r.zone === "basement").map((r) => r.name).sort(), {
      timeout: 20_000,
    })
    .toEqual(["nas", "pve", "vm-1"]);
  expect(await edges(page, ["vm-1", "nas"])).toEqual(["nas connects_to pve", "vm-1 runs_on pve"]);
  const zones = (await (await page.request.get("/api/v1/zones")).json()) as (Zone & { color: string | null })[];
  expect(zones.find((z) => z.name === "basement")?.color).toBe("#3fb8af");
  expect(zones.some((z) => z.name === "lab")).toBe(false);
  await shot(page, "zone-renamed");
});

test("the table sorts, selects several and tags them with Undo", async ({ page }) => {
  await apiCall(page, "PUT", "/api/v1/settings/sources", {
    sources: [
      {
        kind: "manual",
        name: "inventory",
        resources: [
          { name: "lab-alpha", type: "host" },
          { name: "lab-beta", type: "device" },
          { name: "lab-gamma", type: "service" },
        ],
      },
    ],
  });
  await page.goto("/");
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "List" }).click();
  const table = page.getByRole("table", { name: "Resources" });
  await expect(table.getByRole("button", { name: "lab-gamma", exact: true })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("searchbox", { name: "Search resources" }).fill("lab-");

  await table.getByRole("button", { name: "Name" }).click();
  await expect(table.getByRole("columnheader", { name: /Name/ })).toHaveAttribute("aria-sort", "ascending");
  await table.getByLabel("Select lab-alpha").check();
  await table.getByLabel("Select lab-gamma").click({ modifiers: ["Shift"] });
  await expect(table.getByLabel("Select lab-beta")).toBeChecked();
  const bar = page.getByRole("toolbar", { name: "Bulk actions" });
  await expect(bar.getByText("3 selected")).toBeVisible();
  await bar.getByLabel("Tag").fill("lab");
  await shot(page, "table-bulk");
  await bar.getByRole("button", { name: "Add tag" }).click();
  await expect(toast(page, "Tagged 3 “lab”")).toBeVisible();
  await expect
    .poll(async () => (await topology(page)).resources.filter((r) => r.tags.includes("lab")).length, { timeout: 20_000 })
    .toBe(3);
  await expect(table.getByText("lab", { exact: true })).toHaveCount(3);
  await shot(page, "table-tagged");

  await page.keyboard.press("Control+z");
  await expect(toast(page, "Undone")).toBeVisible();
  await expect
    .poll(async () => (await topology(page)).resources.filter((r) => r.tags.includes("lab")).length, { timeout: 20_000 })
    .toBe(0);
});
