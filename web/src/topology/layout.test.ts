import { describe, expect, it } from "vitest";

import type { Resource, ResourceType } from "../api/client";
import { computeLayout, SHARED_ZONE, SPACING } from "./layout";

function resource(id: string, type: ResourceType, zone: string | null, name = id): Resource {
  return {
    id,
    source_id: "s",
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

describe("computeLayout", () => {
  it("is deterministic regardless of input order", () => {
    const a = computeLayout(sample);
    const b = computeLayout([...sample].reverse());

    expect([...b.positions.entries()].sort()).toEqual([...a.positions.entries()].sort());
    expect(b.zones).toEqual(a.zones);
  });

  it("orders zones alphabetically with the shared zone last", () => {
    expect(computeLayout(sample).zones.map((z) => z.name)).toEqual(["a", "b", SHARED_ZONE]);
  });

  it("sorts zone names naturally and reads top to bottom", () => {
    const zones = ["zone-10", "zone-2", "zone-1", "zone-3"].map((z) => resource(z, "host", z));
    const layout = computeLayout(zones);

    expect(layout.zones.map((z) => z.name)).toEqual(["zone-1", "zone-2", "zone-3", "zone-10"]);
    const [first, , third] = layout.zones;
    // Second grid row (zone-3) is in front of (larger z than) the first.
    expect(third && first && third.minZ > first.minZ).toBe(true);
  });

  it("arranges zones in a grid without overlapping", () => {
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
    // 5 zones -> 3 columns, 2 grid rows
    expect(new Set(zones.map((z) => z.minZ)).size).toBe(2);
  });

  it("places each resource inside its zone box", () => {
    const layout = computeLayout(sample);
    for (const r of sample) {
      const p = layout.positions.get(r.id);
      const zone = layout.zones.find((z) => z.name === (r.zone ?? SHARED_ZONE));
      expect(p && zone).toBeTruthy();
      if (!p || !zone) continue;
      expect(p.x).toBeGreaterThan(zone.minX);
      expect(p.x).toBeLessThan(zone.maxX);
      expect(p.z).toBeGreaterThan(zone.minZ);
      expect(p.z).toBeLessThan(zone.maxZ);
    }
  });

  it("puts edge resources in front of infrastructure", () => {
    const layout = computeLayout(sample);
    const web = layout.positions.get("web");
    const host = layout.positions.get("host");
    expect(web && host && web.z > host.z).toBe(true);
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
        expect(Math.hypot(a.x - b.x, a.z - b.z)).toBeGreaterThanOrEqual(SPACING - 1e-9);
      }
    }
  });

  it("handles an empty inventory", () => {
    const layout = computeLayout([]);
    expect(layout.positions.size).toBe(0);
    expect(layout.zones).toEqual([]);
  });

  it("draws declared zones also while they are empty, once each", () => {
    const layout = computeLayout(sample, ["rack", "a"]);
    expect(layout.zones.map((z) => z.name)).toEqual(["a", "b", "rack", SHARED_ZONE]);
    expect(layout.positions.size).toBe(sample.length);
    const empty = computeLayout([], ["new-zone"]);
    expect(empty.zones.map((z) => z.name)).toEqual(["new-zone"]);
  });
});

describe("the topology follows what runs on what (homelab test 2026-11-03)", () => {
  it("puts a guest's containers next to it in its row", () => {
    const r = (id: string, type: ResourceType) => resource(id, type, "pve");
    const resources = [r("node", "host"), r("b-guest", "container"), r("a-guest", "container"), r("z-app", "container"), r("y-app", "container")];
    const relations = [
      { id: "1", type: "runs_on" as const, origin: "discovered" as const, from_id: "a-guest", to_id: "node" },
      { id: "2", type: "runs_on" as const, origin: "discovered" as const, from_id: "b-guest", to_id: "node" },
      { id: "3", type: "runs_on" as const, origin: "discovered" as const, from_id: "z-app", to_id: "a-guest" },
      { id: "4", type: "runs_on" as const, origin: "discovered" as const, from_id: "y-app", to_id: "b-guest" },
    ];
    const layout = computeLayout(resources, [], relations);
    const row = ["a-guest", "b-guest", "y-app", "z-app"].sort((a, b) => (layout.positions.get(a)?.x ?? 0) - (layout.positions.get(b)?.x ?? 0));
    expect(row).toEqual(["a-guest", "z-app", "b-guest", "y-app"]);
    // Without relations, by type and name as before.
    const flat = computeLayout(resources);
    const plain = ["a-guest", "b-guest", "y-app", "z-app"].sort((a, b) => (flat.positions.get(a)?.x ?? 0) - (flat.positions.get(b)?.x ?? 0));
    expect(plain).toEqual(["a-guest", "b-guest", "y-app", "z-app"]);
  });
});
