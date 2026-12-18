import { expect, type Page, test } from "@playwright/test";

import { apiCall } from "./helpers";

// How the city draws (review of ADR 0018): a live status change reaches the shader,
// an orbit is no click, frames run only while something moves, a hover builds no new
// buffers, and the invisible hit boxes are not drawn.

type Stats = { frames: number; mismatched: number; hatched: number; invisible: number; shadows: boolean };
type Probe = { project: (id: string) => { x: number; y: number } | null; stats: () => Stats };
type Gl = { created: number };

test.use({ contextOptions: { reducedMotion: "no-preference" } });

async function topology(page: Page) {
  return (await (await page.request.get("/api/v1/topology")).json()) as {
    resources: { id: string; name: string; status: string }[];
    relations: { from_id: string; to_id: string; type: string }[];
  };
}

async function status(page: Page, name: string): Promise<string | undefined> {
  return (await topology(page)).resources.find((r) => r.name === name)?.status;
}

const stats = (page: Page) => page.evaluate(() => (window as unknown as { __nexus3d: Probe }).__nexus3d.stats());
const at = (page: Page, id: string) =>
  page.evaluate((r) => (window as unknown as { __nexus3d: Probe }).__nexus3d.project(r), id);
const buffers = (page: Page) => page.evaluate(() => (window as unknown as { __gl: Gl }).__gl.created);
const details = (page: Page) => page.getByRole("complementary", { name: "Resource details" });

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    const gl = { created: 0 };
    (window as unknown as { __gl: Gl }).__gl = gl;
    for (const proto of [WebGL2RenderingContext.prototype, WebGLRenderingContext.prototype]) {
      const create = Object.getOwnPropertyDescriptor(proto, "createBuffer")?.value as (
        this: WebGLRenderingContext,
      ) => WebGLBuffer;
      proto.createBuffer = function (this: WebGLRenderingContext) {
        gl.created += 1;
        return create.call(this);
      };
    }
  });
  await page.goto("/");
  // The city's code and software WebGL start slowly on a two-core runner.
  await expect(page.getByLabel("3D city")).toBeVisible({ timeout: 20_000 });
  await page.waitForFunction(() => "__nexus3d" in window);
  await page.waitForTimeout(2500); // the buildings rise on the first view
});

test("a status change while watching reaches the shader", async ({ page }) => {
  try {
    // From the demo as it is without faults, whatever a test before left behind.
    await apiCall(page, "DELETE", "/api/v1/simulation/faults");
    await expect.poll(() => status(page, "traefik"), { timeout: 20_000 }).toBe("healthy");
    await expect.poll(async () => (await stats(page)).mismatched).toBe(0);
    // The count once it holds still (the city may still be drawing the cleared faults).
    let before = -1;
    await expect
      .poll(async () => {
        const now = (await stats(page)).hatched;
        const settled = now === before;
        before = now;
        return settled;
      }, { intervals: [500] })
      .toBe(true);
    await apiCall(page, "PUT", "/api/v1/simulation/faults/proxy-misrouting");
    await expect.poll(() => status(page, "traefik"), { timeout: 20_000 }).toBe("degraded");
    // Hatched now, and every shader samples exactly the maps its material has.
    await expect.poll(async () => (await stats(page)).hatched).toBeGreaterThan(before);
    expect((await stats(page)).mismatched).toBe(0);
    await apiCall(page, "DELETE", "/api/v1/simulation/faults");
    await expect.poll(() => status(page, "traefik"), { timeout: 20_000 }).toBe("healthy");
    await expect.poll(async () => (await stats(page)).hatched).toBe(before);
    expect((await stats(page)).mismatched).toBe(0);
    // The hit boxes answer the pointer but are not drawn.
    expect((await stats(page)).invisible).toBe(0);
  } finally {
    await apiCall(page, "DELETE", "/api/v1/simulation/faults");
  }
});

/** Selects a healthy resource without arcs; its name. */
async function selectLonely(page: Page): Promise<string> {
  const t = await topology(page);
  const arcEnds = new Set(
    t.relations.filter((r) => !["runs_on", "member_of"].includes(r.type)).flatMap((r) => [r.from_id, r.to_id]),
  );
  const lonely = t.resources.find((r) => !arcEnds.has(r.id) && r.status === "healthy");
  if (!lonely) throw new Error("no resource without arcs");
  const point = await at(page, lonely.id);
  if (!point) throw new Error("not in the city");
  await page.mouse.click(point.x, point.y);
  await expect(details(page).getByRole("heading", { name: lonely.name })).toBeVisible();
  await page.mouse.move(5, 400);
  return lonely.name;
}

test("a selection without arcs draws no frames", async ({ page }) => {
  await selectLonely(page);
  await page.waitForTimeout(800);
  const still = (await stats(page)).frames;
  await page.waitForTimeout(1500);
  expect((await stats(page)).frames - still).toBeLessThanOrEqual(2);
});

test("hovering rebuilds no labels or arcs", async ({ page }) => {
  const t = await topology(page);
  const [a, b] = await Promise.all(t.resources.slice(0, 2).map((r) => at(page, r.id)));
  if (!a || !b) throw new Error("not in the city");
  await page.waitForTimeout(500);
  const created = await buffers(page);
  for (let i = 0; i < 10; i++) {
    await page.mouse.move(a.x, a.y);
    await page.waitForTimeout(40);
    await page.mouse.move(b.x, b.y);
    await page.waitForTimeout(40);
  }
  await page.mouse.move(5, 400);
  expect((await buffers(page)) - created).toBeLessThanOrEqual(2);
});

test("an orbit on the ground keeps the selection, a click clears it", async ({ page }) => {
  const name = await selectLonely(page);
  const box = await page.getByLabel("3D city").boundingBox();
  if (!box) throw new Error("no canvas");
  const ground = { x: box.x + box.width - 60, y: box.y + 60 };
  await page.mouse.move(ground.x, ground.y);
  await page.mouse.down();
  await page.mouse.move(ground.x - 80, ground.y + 40, { steps: 8 });
  await page.mouse.move(ground.x - 160, ground.y + 60, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(300);
  await expect(details(page).getByRole("heading", { name })).toBeVisible();
  await page.mouse.click(ground.x - 160, ground.y + 60);
  await expect(details(page)).toBeHidden();
});

test("Auto keeps shadows when frames come only now and then", async ({ page }) => {
  // Review of the city upgrade: pauses between on-demand frames counted as slow frames.
  await page.evaluate(() => {
    window.localStorage.removeItem("nexus3d.city-effects");
  });
  await page.reload();
  await page.waitForFunction(() => "__nexus3d" in window);
  await page.waitForTimeout(2500);
  const t = await topology(page);
  const [a] = await Promise.all(t.resources.slice(0, 1).map((r) => at(page, r.id)));
  if (!a) throw new Error("not in the city");
  for (let i = 0; i < 14; i++) {
    await page.mouse.move(a.x, a.y);
    await page.waitForTimeout(300);
    await page.mouse.move(5, 400);
    await page.waitForTimeout(300);
  }
  expect((await stats(page)).shadows).toBe(true);
  await page.getByRole("button", { name: "Legend" }).click();
  await expect(page.getByText("Plain in this session: frames were slow here.")).toHaveCount(0);
});

