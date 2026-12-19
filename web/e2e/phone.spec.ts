import { expect, test } from "@playwright/test";

import { apiCall, apiPost } from "./helpers";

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

// The header at every common width (hardening pass): nothing wider than the screen,
// no control over another, every function reachable, also from the keyboard.
const WIDTHS = [320, 360, 390, 414, 600, 768, 820, 1024, 1280, 1440];

for (const width of WIDTHS) {
  test(`the header fits ${String(width)} px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: width < 700 ? 800 : 900 });
    await page.goto("/");
    const header = page.locator("header");
    await expect(header.getByRole("group", { name: "View" })).toBeVisible();
    const report = await page.evaluate(() => {
      const box = (e: Element) => e.getBoundingClientRect();
      const header = document.querySelector("header");
      if (!header) return { wide: -1, outside: ["no header"], overlaps: [] };
      const controls = [...header.querySelectorAll("button, a, [role=group]")].filter((e) => {
        const b = box(e);
        return b.width > 0 && b.height > 0 && !e.parentElement?.closest("[role=group]");
      });
      const name = (e: Element) => (e.getAttribute("aria-label") ?? e.textContent).trim().slice(0, 20);
      const outside = controls.filter((e) => box(e).left < 0 || box(e).right > window.innerWidth).map(name);
      const overlaps: string[] = [];
      for (const [i, a] of controls.entries()) {
        for (const b of controls.slice(i + 1)) {
          if (a.contains(b) || b.contains(a)) continue;
          const p = box(a);
          const q = box(b);
          if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 1 && q.top < p.bottom - 1) {
            overlaps.push(`${name(a)} / ${name(b)}`);
          }
        }
      }
      return { wide: document.documentElement.scrollWidth - window.innerWidth, outside, overlaps };
    });
    await page.screenshot({ path: testInfo.outputPath(`header-${String(width)}.png`) });
    expect(report).toEqual({ wide: 0, outside: [], overlaps: [] });
    expect((await header.boundingBox())?.height).toBeLessThanOrEqual(width < 768 ? 90 : 48);

    // The sources: one small control at every width, their list on click.
    const sources = header.getByRole("button", { name: /^Sources: / });
    await sources.click();
    const list = page.getByRole("dialog", { name: "Sources" });
    await expect(list.getByRole("list", { name: "Sources" })).toBeVisible();
    const listBox = await list.boundingBox();
    expect(listBox && listBox.x >= 0 && listBox.x + listBox.width <= width).toBe(true);
    await page.keyboard.press("Escape");
    await expect(sources).toBeFocused();

    // Every function stays reachable: inline, or under "More" below 1280 px, which
    // opens and closes from the keyboard.
    if (width < 1280) {
      const more = header.getByRole("button", { name: "More" });
      await more.focus();
      await page.keyboard.press("Enter");
      await expect(more).toHaveAttribute("aria-expanded", "true");
      const panel = page.locator(`[id="${(await more.getAttribute("aria-controls")) ?? ""}"]`);
      const box = await panel.boundingBox();
      expect(box && box.x >= 0 && box.x + box.width <= width).toBe(true);
    }
    for (const name of ["Settings", "Sign out"]) {
      await expect(header.getByRole("button", { name, exact: true })).toBeVisible();
    }
    await expect(header.getByRole("button", { name: /^Account of/ })).toBeVisible();
    if (width < 1280) {
      const more = header.getByRole("button", { name: "More" });
      await page.keyboard.press("Escape");
      await expect(more).toHaveAttribute("aria-expanded", "false");
      await expect(more).toBeFocused();
    }
    for (const name of [/^Simulate/, /^Alerts/, /^Search/, /^Add$/]) {
      await expect(header.getByRole("button", { name })).toBeVisible();
    }
  });
}

test("a panel at tablet width lies over the list instead of crushing it", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 900 });
  await page.goto("/");
  await page.locator("header").getByRole("button", { name: "List", exact: true }).click();
  await page.getByRole("region", { name: "Inventory" }).getByText("postgres", { exact: true }).first().click();
  await expect(page.getByRole("complementary", { name: "Resource details" })).toBeVisible();
  const list = await page.getByRole("region", { name: "Inventory" }).boundingBox();
  expect(list?.width).toBeGreaterThan(300);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBe(0);
});

test("a very long name or zone stays inside the list and the panel", async ({ page }) => {
  const zone = `zone-${"z".repeat(90)}`;
  const name = `n${"x".repeat(99)}`;
  const added = await apiPost<{ source: string }>(page, "/api/v1/inventory/manual", {
    resource: { name, type: "service", zone },
  });
  try {
    await page.goto("/");
    await page.locator("header").getByRole("button", { name: "List", exact: true }).click();
    const table = page.getByRole("table", { name: "Resources" });
    await expect(table.getByRole("button", { name, exact: true })).toBeVisible();
    // The zone is cut with an ellipsis instead of widening its column (it pushed the
    // source and tags off the screen).
    const zoneColumn = await table.getByRole("columnheader", { name: "Zone" }).boundingBox();
    expect(zoneColumn?.width).toBeLessThan(260);
    await table.getByRole("button", { name, exact: true }).click();
    const details = page.getByRole("complementary", { name: "Resource details" });
    const close = await details.getByRole("button", { name: /Close/ }).boundingBox();
    const eyebrow = await details.getByText(zone).boundingBox();
    expect(close && eyebrow && eyebrow.x + eyebrow.width <= close.x + 1).toBe(true);
  } finally {
    await apiCall(page, "DELETE", `/api/v1/inventory/manual/${added.source}/${name}`);
  }
});

// Many sources, some failing (maintainer's homelab): the header keeps to one small
// control, never a list that widens the page.
for (const width of [320, 768, 1024, 1280, 1440, 2000]) {
  test(`many sources keep the header in shape at ${String(width)} px`, async ({ page }) => {
    const now = new Date().toISOString();
    const sources = Array.from({ length: 14 }, (_, i) => ({
      id: `00000000-0000-7000-8000-${String(i).padStart(12, "0")}`,
      name: `docker-host-with-a-long-name-${String(i)}`,
      kind: "docker",
      capabilities: ["sync_resources"],
      last_sync_at: now,
      last_sync_error: i < 3 ? "tls" : null,
      last_sync_detail: i < 3 ? "certificate rejected: certificate has expired" : null,
      resource_count: 4, // a source without any is left out of the header's list
      managed_by: "console",
    }));
    await page.route("**/api/v1/sources", (route) => route.fulfill({ json: sources }));
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/");
    const button = page.locator("header").getByRole("button", { name: "Sources: 3 of 14 cannot be read" });
    await expect(button).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBe(0);
    const header = await page.locator("header").boundingBox();
    expect(header?.height).toBeLessThanOrEqual(width < 768 ? 90 : 48);
    const box = await button.boundingBox();
    expect(box && box.x >= 0 && box.x + box.width <= width).toBe(true);
    await button.click();
    const dialog = page.getByRole("dialog", { name: "Sources" });
    await expect(dialog.getByRole("listitem")).toHaveCount(14);
    const shown = await dialog.boundingBox();
    expect(shown && shown.x >= 0 && shown.x + shown.width <= width && shown.y + shown.height <= 800).toBe(true);
    // The list scrolls inside itself.
    expect(await dialog.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
  });
}
