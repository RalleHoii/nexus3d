import { describe, expect, it } from "vitest";

import type { Resource, ResourceType } from "../api/client";
import { LOT } from "../city/layout";
import { computeLayout } from "./layout";

function resource(id: string, type: ResourceType, zone: string | null, name = id, source = "s"): Resource {
  return {
    id,
    source_id: source,
    external_id: id,
    type,
    name,
    zone,
    attributes: {},
    status: "healthy",
    stale: false,
    simulated: false,
    flapping: false, unconfirmed: false,
    last_seen_at: "2026-01-01T00:00:00Z",
  };
}

const sample = [
  resource("web", "website", "b"),
  resource("proxy", "proxy", "b"),
  resource("app1", "container", "b"),
  resource("app2", "container", "b"),
  resource("db", "database", "a"),
  resource("host", "host", "a"),
  resource("mesh", "network", null),
];
const NAMES = new Map([["s", "homelab"]]);

const runsOn = (id: string, from: string, to: string) =>
  ({ id, type: "runs_on" as const, origin: "discovered" as const, from_id: from, to_id: to });

function inside(p: { x: number; z: number }, box: { minX: number; maxX: number; minZ: number; maxZ: number }) {
  return p.x > box.minX && p.x < box.maxX && p.z > box.minZ && p.z < box.maxZ;
}

describe("computeLayout", () => {
  it("is deterministic regardless of input order", () => {
    const a = computeLayout(sample, [], [], NAMES);
    const b = computeLayout([...sample].reverse(), [], [], NAMES);

    expect([...b.positions.entries()].sort()).toEqual([...a.positions.entries()].sort());
    expect(b.zones).toEqual(a.zones);
  });

  it("groups resources without a zone by their source, not in a cross-zone heap", () => {
    const layout = computeLayout(sample, [], [], NAMES);
    expect(layout.zones.map((z) => z.name)).toEqual(["a", "b", "homelab"]);
    expect(layout.zones.map((z) => z.zone)).toEqual(["a", "b", null]);
    expect(new Set(layout.zones.map((z) => z.key)).size).toBe(3);
  });

  it("sorts zone names naturally", () => {
    const zones = ["zone-10", "zone-2", "zone-1", "zone-3"].map((z) => resource(z, "host", z));
    expect(computeLayout(zones).zones.map((z) => z.name)).toEqual(["zone-1", "zone-2", "zone-3", "zone-10"]);
  });

  it("arranges zones without overlapping", () => {
    const many = ["a", "b", "c", "d", "e"].map((zone) => resource(zone, "host", zone));
    const zones = computeLayout(many).zones;
    for (let i = 0; i < zones.length; i++) {
      for (let j = i + 1; j < zones.length; j++) {
        const a = zones[i];
        const b = zones[j];
        if (!a || !b) continue;
        const apart = a.maxX <= b.minX || b.maxX <= a.minX || a.maxZ <= b.minZ || b.maxZ <= a.minZ;
        expect(apart).toBe(true);
      }
    }
  });

  it("places each resource inside its zone box", () => {
    const layout = computeLayout(sample, [], [], NAMES);
    for (const r of sample) {
      const p = layout.positions.get(r.id);
      const zone = layout.zones.find((z) => z.name === (r.zone ?? "homelab"));
      expect(p && zone && inside(p, zone)).toBe(true);
    }
  });

  it("puts edge resources in front of infrastructure", () => {
    const layout = computeLayout([resource("w", "website", "x"), resource("n", "network", "x")]);
    const web = layout.positions.get("w");
    const net = layout.positions.get("n");
    expect(web && net && web.z > net.z).toBe(true);
  });

  it("never places two resources on the same spot", () => {
    const many = Array.from({ length: 120 }, (_, i) =>
      resource(`r${String(i)}`, i % 2 ? "container" : "host", `z${String(i % 4)}`),
    );
    const points = [...computeLayout(many).positions.values()];
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) {
        const a = points[i];
        const b = points[j];
        if (!a || !b) continue;
        expect(Math.hypot(a.x - b.x, a.z - b.z)).toBeGreaterThanOrEqual(LOT / 2);
      }
    }
  });

  it("handles an empty inventory", () => {
    const layout = computeLayout([]);
    expect(layout.positions.size).toBe(0);
    expect(layout.zones).toEqual([]);
    expect(layout.blocks).toEqual([]);
  });

  it("draws declared zones also while they are empty, once each", () => {
    const layout = computeLayout(sample, ["rack", "a"], [], NAMES);
    expect(layout.zones.map((z) => z.name)).toEqual(["a", "b", "rack", "homelab"]);
    expect(layout.positions.size).toBe(sample.length);
    const empty = computeLayout([], ["new-zone"]);
    expect(empty.zones.map((z) => z.name)).toEqual(["new-zone"]);
  });
});

describe("the topology is grouped like the city (finding 10 of 2026-11-05)", () => {
  // A Proxmox node, a guest with Docker and fifty containers on it.
  const node = resource("node", "host", null, "srv01", "pve");
  const guest = resource("guest", "vm", null, "docker01", "pve");
  const apps = Array.from({ length: 50 }, (_, i) => resource(`app${String(i)}`, "container", null, `app${String(i)}`, "pve"));
  const relations = [runsOn("g", "guest", "node"), ...apps.map((a, i) => runsOn(String(i), a.id, "guest"))];
  const layout = computeLayout([node, guest, ...apps], [], relations, new Map([["pve", "proxmox"]]), new Map([["pve", "proxmox"]]));

  it("does not put fifty containers in one row", () => {
    const rows = new Set(apps.map((a) => layout.positions.get(a.id)?.z));
    expect(rows.size).toBeGreaterThan(1);
    const xs = apps.map((a) => layout.positions.get(a.id)?.x ?? 0);
    expect(Math.max(...xs) - Math.min(...xs)).toBeLessThan(layout.width);
  });

  it("draws the guest as a block that holds its containers", () => {
    const block = layout.blocks.find((b) => b.name === "docker01");
    expect(block).toBeDefined();
    for (const a of apps) {
      const p = layout.positions.get(a.id);
      expect(p && block && inside(p, block)).toBe(true);
    }
  });

  it("names the district after the node, not cross-zone", () => {
    expect(layout.zones.map((z) => z.name)).not.toContain("cross-zone");
    expect(layout.zones).toHaveLength(1);
  });
});
