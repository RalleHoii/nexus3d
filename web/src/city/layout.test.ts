import { describe, expect, it } from "vitest";

import type { Resource, ResourceType } from "../api/client";
import { SHARED_ZONE } from "../topology/layout";
import { syntheticTopology } from "../topology/synthetic";
import { RESOURCE_TYPES } from "../topology/vocabulary";
import { type City, cityLayout, LOT, PER_ROW, SHAPE } from "./layout";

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

function overlaps(city: City): string[] {
  const boxes = [...city.lots].map(([id, l]) => ({
    id,
    minX: l.x - l.shape.w / 2,
    maxX: l.x + l.shape.w / 2,
    minZ: l.z - l.shape.d / 2,
    maxZ: l.z + l.shape.d / 2,
  }));
  const found: string[] = [];
  for (const [i, a] of boxes.entries()) {
    for (const b of boxes.slice(i + 1)) {
      if (a.minX < b.maxX && b.minX < a.maxX && a.minZ < b.maxZ && b.minZ < a.maxZ) found.push(`${a.id}/${b.id}`);
    }
  }
  return found;
}

describe("the city layout (ADR 0018)", () => {
  it("places every resource exactly once, inside its district, without overlaps", () => {
    const { resources } = syntheticTopology(300);
    const city = cityLayout(resources);
    expect(city.lots.size).toBe(300);
    expect(overlaps(city)).toEqual([]);
    for (const r of resources) {
      const lot = city.lots.get(r.id);
      const district = city.districts.find((d) => d.name === r.zone);
      expect(lot && district).toBeTruthy();
      if (!lot || !district) continue;
      expect(lot.x - lot.shape.w / 2).toBeGreaterThanOrEqual(district.minX);
      expect(lot.x + lot.shape.w / 2).toBeLessThanOrEqual(district.maxX);
      expect(lot.z - lot.shape.d / 2).toBeGreaterThanOrEqual(district.minZ);
      expect(lot.z + lot.shape.d / 2).toBeLessThanOrEqual(district.maxZ);
    }
  });

  it("keeps districts apart", () => {
    const city = cityLayout(syntheticTopology(300).resources);
    for (const [i, a] of city.districts.entries()) {
      for (const b of city.districts.slice(i + 1)) {
        const apart = a.maxX <= b.minX || b.maxX <= a.minX || a.maxZ <= b.minZ || b.maxZ <= a.minZ;
        expect(apart, `${a.name}/${b.name}`).toBe(true);
      }
    }
  });

  it("gives the same city for the same inventory, in any order", () => {
    const { resources } = syntheticTopology(80);
    const one = cityLayout(resources);
    const two = cityLayout([...resources].reverse());
    expect([...two.lots].sort()).toEqual([...one.lots].sort());
    expect(two.districts).toEqual(one.districts);
  });

  it("puts the edge in front and the infrastructure at the back", () => {
    const city = cityLayout([
      resource("site", "website", "a"),
      resource("proxy", "proxy", "a"),
      resource("app", "service", "a"),
      resource("db", "database", "a"),
      resource("host", "host", "a"),
    ]);
    const z = (id: string) => city.lots.get(id)?.z ?? Number.NaN;
    expect(z("site")).toBeGreaterThan(z("proxy"));
    expect(z("proxy")).toBeGreaterThan(z("app"));
    expect(z("app")).toBeGreaterThan(z("db"));
    expect(z("db")).toBeGreaterThan(z("host"));
  });

  it("starts a second row instead of a long one", () => {
    const many = Array.from({ length: PER_ROW + 2 }, (_, i) => resource(`c${String(i)}`, "container", "a"));
    const city = cityLayout(many);
    const rows = new Set([...city.lots.values()].map((l) => l.z));
    expect(rows.size).toBe(2);
    const district = city.districts[0];
    expect(district && district.maxX - district.minX).toBeLessThanOrEqual(PER_ROW * LOT + 3);
  });

  it("draws declared empty zones and puts resources without a zone last", () => {
    const city = cityLayout([resource("mesh", "network", null), resource("x", "host", "zone-10")], ["zone-2"]);
    expect(city.districts.map((d) => d.name)).toEqual(["zone-2", "zone-10", SHARED_ZONE]);
  });

  it("gives resources without a zone a district per source, after the zones (not one heap)", () => {
    const of = (id: string, type: ResourceType, zone: string | null, source: string) => ({
      ...resource(id, type, zone),
      source_id: source,
    });
    const resources = [
      of("h1", "host", null, "s-nexus"), of("c1", "container", null, "s-nexus"),
      of("h2", "host", null, "s-proxy"), of("c2", "container", null, "s-proxy"),
      of("x", "host", "lab", "s-lab"),
    ];  
    const names = new Map([["s-nexus", "docker-nexus01"], ["s-proxy", "docker-proxy01"], ["s-lab", "lab"]]);
    const city = cityLayout(resources, [], [], names);
    expect(city.districts.map((d) => [d.name, d.zone])).toEqual([
      ["lab", "lab"],
      ["docker-nexus01", null],
      ["docker-proxy01", null],
    ]);
    // A source named like a zone is still another district.
    const clash = cityLayout([of("y", "host", null, "s-lab"), ...resources.slice(4)], [], [], names);
    expect(new Set(clash.districts.map((d) => d.key)).size).toBe(2);
    const nexus = city.districts.find((d) => d.name === "docker-nexus01");
    expect(city.lots.get("c1")?.district).toBe(nexus?.key);
    expect(overlaps(city)).toEqual([]);
  });

  it("knows a shape for every type, lower than wide for flat ones", () => {
    for (const type of RESOURCE_TYPES) expect(SHAPE[type].h).toBeGreaterThan(0);
    expect(SHAPE.website.h).toBeGreaterThan(SHAPE.certificate.h);
  });

  it("keeps a large district roughly square instead of a long strip (review M8b #8)", () => {
    const many = Array.from({ length: 300 }, (_, i) => resource(`c${String(i)}`, "container", "lab"));
    const city = cityLayout(many);
    const [d] = city.districts;
    if (!d) throw new Error("no district");
    const aspect = (d.maxZ - d.minZ) / (d.maxX - d.minX);
    expect(aspect).toBeLessThan(2);
    expect(aspect).toBeGreaterThan(0.5);
    expect(overlaps(city)).toEqual([]);
    expect(city.lots.size).toBe(300);
  });
});
