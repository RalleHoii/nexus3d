import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

// The city (ADR 0018): the default 3D view; a failure shows as a dark building with a
// red ring and red arcs; buildings are selected like nodes; the legend is honest.

type Probe = { project: (id: string) => { x: number; y: number } | null };

async function resourceId(page: Page, name: string): Promise<string> {
  const topology = (await (await page.request.get("/api/v1/topology")).json()) as {
    resources: { id: string; name: string; status: string }[];
  };
  const found = topology.resources.find((r) => r.name === name);
  if (!found) throw new Error(`no ${name}`);
  return found.id;
}

async function status(page: Page, name: string): Promise<string | undefined> {
  const topology = (await (await page.request.get("/api/v1/topology")).json()) as {
    resources: { name: string; status: string }[];
  };
  return topology.resources.find((r) => r.name === name)?.status;
}

test("the city shows a failure, selects buildings and explains itself", async ({ page }, testInfo) => {
  try {
    await page.goto("/");
    await expect(page.getByRole("group", { name: "View" }).getByRole("button", { name: "City" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(page.getByLabel("3D city")).toBeVisible();

    await apiCall(page, "PUT", "/api/v1/simulation/faults/database-outage");
    await expect.poll(() => status(page, "postgres"), { timeout: 20_000 }).toBe("down");
    await page.waitForTimeout(500);
    await testInfo.attach("city with postgres down", { body: await page.screenshot(), contentType: "image/png" });

    // A building is selected like a node in the topology.
    const id = await resourceId(page, "postgres");
    await page.waitForFunction(() => "__nexus3d" in window);
    const point = await page.evaluate((r) => (window as unknown as { __nexus3d: Probe }).__nexus3d.project(r), id);
    if (!point) throw new Error("postgres is not in the city");
    await page.mouse.click(point.x, point.y);
    await expect(page.getByRole("complementary", { name: "Resource details" }).getByRole("heading", { name: "postgres" })).toBeVisible();

    await page.getByRole("button", { name: "Legend" }).click();
    await expect(page.getByText(/Height shows the type, and grows with how much depends on it/)).toBeVisible();
    // Effects can be chosen; the choice stays in this browser.
    await page.getByRole("button", { name: "Plain" }).click();
    await expect(page.getByRole("button", { name: "Plain" })).toHaveAttribute("aria-pressed", "true");
    expect(await page.evaluate(() => window.localStorage.getItem("nexus3d.city-effects"))).toBe("light");
    await page.getByRole("button", { name: "Auto" }).click();

    // The chosen view is kept.
    await page.getByRole("group", { name: "View" }).getByRole("button", { name: "Topology" }).click();
    await page.reload();
    await expect(page.getByRole("group", { name: "View" }).getByRole("button", { name: "Topology" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  } finally {
    await apiCall(page, "DELETE", "/api/v1/simulation/faults");
    await page.evaluate(() => {
      window.localStorage.removeItem("nexus3d.view");
    });
  }
});
