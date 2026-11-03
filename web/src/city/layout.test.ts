import { describe, expect, it } from "vitest";

import type { Relation, Resource, ResourceType } from "../api/client";
import { SHARED_ZONE } from "../topology/layout";
import { syntheticTopology } from "../topology/synthetic";
import { RESOURCE_TYPES } from "../topology/vocabulary";
import { BLOCK_GAP, BLOCK_PAD, type City, cityLayout, LOT, PER_ROW, SHAPE } from "./layout";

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

/** The maintainer's homelab as the test of 2026-11-03 saw it: one Proxmox node with eight
 * LXC, five of them with Docker (their Docker host merged into the guest), 45
 * containers in Compose projects; and the websites with their DNS records and
 * certificates in a district of their own. */
function homelab(): { resources: Resource[]; relations: Relation[]; kinds: Map<string, string> } {
  const resources: Resource[] = [];
  const relations: Relation[] = [];
  const add = (id: string, type: ResourceType, zone: string, source: string, attributes: Record<string, string> = {}) => {
    resources.push({ ...resource(id, type, zone), source_id: source, attributes });
  };
  const runsOn = (from: string, to: string) => {
    relations.push({ id: `rel-${String(relations.length).padStart(3, "0")}`, type: "runs_on", origin: "discovered", from_id: from, to_id: to });
  };
  add("srv01", "host", "pve", "pve");
  const guests = ["mgmt01", "media01", "proxy01", "monitor01", "home01", "dns01", "backup01", "vault01"];
  const docker: Record<string, number> = { mgmt01: 12, media01: 11, proxy01: 9, monitor01: 8, home01: 5 };
  for (const g of guests) {
    add(g, "container", "pve", "pve");
    runsOn(g, "srv01");
    for (let i = 0; i < (docker[g] ?? 0); i++) {
      const id = `${g}-c${String(i).padStart(2, "0")}`;
      add(id, "container", "pve", `docker-${g}`, { project: i % 3 === 0 ? `${g}-core` : `${g}-apps` });
      runsOn(id, g);
    }
  }
  for (const site of ["shop", "blog", "mail"]) {
    add(`site:${site}`, "website", "websites", "probe");
    add(`dns:${site}`, "dns_record", "websites", "probe");
    add(`cert:${site}`, "certificate", "websites", "probe");
    relations.push({ id: `dep-${site}`, type: "depends_on", origin: "discovered", from_id: `site:${site}`, to_id: `dns:${site}` });
  }
  return { resources, relations, kinds: new Map([["pve", "proxmox"]]) };
}

function apart(a: { minX: number; maxX: number; minZ: number; maxZ: number }, b: typeof a, gap = 0): boolean {
  return a.maxX + gap <= b.minX || b.maxX + gap <= a.minX || a.maxZ + gap <= b.minZ || b.maxZ + gap <= a.minZ;
}

describe("what runs on what in the city (homelab test 2026-11-03)", () => {
  const { resources, relations, kinds } = homelab();
  const city = cityLayout(resources, [], relations, new Map(), kinds);

  it("makes the node a district, each guest a block, and the websites a district of their own", () => {
    expect(resources.filter((r) => r.type === "container" && r.source_id !== "pve")).toHaveLength(45);
    expect(city.districts.map((d) => d.name)).toEqual(["pve", "websites"]);
    // Largest first; a guest without Docker is a block of one building.
    expect(city.blocks.map((b) => [b.name, [...city.lots.values()].filter((l) => l.block === b.key).length])).toEqual([
      ["mgmt01", 13],
      ["media01", 12],
      ["proxy01", 10],
      ["monitor01", 9],
      ["home01", 6],
      ["backup01", 1],
      ["dns01", 1],
      ["vault01", 1],
    ]);
    const pve = city.districts.find((d) => d.name === "pve");
    for (const b of city.blocks) expect(b.district).toBe(pve?.key);
    // The containers stand in their guest's block; the node and the websites stand loose.
    expect(city.lots.get("mgmt01-c03")?.block).toBe(city.blocks[0]?.key);
    expect(city.lots.get("srv01")?.block).toBeUndefined();
    expect(city.lots.get("site:shop")?.block).toBeUndefined();
    expect(city.lots.get("site:shop")?.district).toBe(city.districts[1]?.key);
  });

  it("keeps blocks apart, wider than buildings, each inside its district, with every building inside its block", () => {
    expect(overlaps(city)).toEqual([]);
    for (const [i, a] of city.blocks.entries()) {
      for (const b of city.blocks.slice(i + 1)) expect(apart(a, b), `${a.name}/${b.name}`).toBe(true);
      const district = city.districts.find((d) => d.key === a.district);
      if (!district) throw new Error("no district");
      expect(a.minX).toBeGreaterThanOrEqual(district.minX);
      expect(a.maxX).toBeLessThanOrEqual(district.maxX);
      expect(a.minZ).toBeGreaterThanOrEqual(district.minZ);
      expect(a.maxZ).toBeLessThanOrEqual(district.maxZ);
    }
    for (const [id, lot] of city.lots) {
      const block = city.blocks.find((b) => b.key === lot.block);
      if (!block) continue;
      expect(lot.x - lot.shape.w / 2, id).toBeGreaterThanOrEqual(block.minX);
      expect(lot.x + lot.shape.w / 2, id).toBeLessThanOrEqual(block.maxX);
      expect(lot.z - lot.shape.d / 2, id).toBeGreaterThanOrEqual(block.minZ);
      expect(lot.z + lot.shape.d / 2, id).toBeLessThanOrEqual(block.maxZ);
    }
    // Between blocks there is more room than between two buildings of one block.
    expect(BLOCK_GAP - 2 * BLOCK_PAD).toBeGreaterThan(LOT - Math.max(...Object.values(SHAPE).map((s) => s.w)));
  });

  it("puts the guest first in its block and a Compose project together", () => {
    const block = city.blocks[0];
    const lots = [...city.lots].filter(([, l]) => l.block === block?.key);
    const order = lots.sort(([, a], [, b]) => b.z - a.z || a.x - b.x).map(([id]) => id);
    expect(order[0]).toBe("mgmt01");
    const projects = order.slice(1).map((id) => resources.find((r) => r.id === id)?.attributes.project);
    expect(projects).toEqual([...projects].sort());
  });

  it("is the same city for the same inventory, in any order", () => {
    const again = cityLayout([...resources].reverse(), [], [...relations].reverse(), new Map(), kinds);
    expect([...again.lots].sort()).toEqual([...city.lots].sort());
    expect(again.blocks).toEqual(city.blocks);
    expect(again.districts).toEqual(city.districts);
  });

  it("gives each node of a cluster its district", () => {
    const two = homelab();
    two.resources.push({ ...resource("srv02", "host", "pve"), source_id: "pve" }, { ...resource("ci01", "container", "pve"), source_id: "pve" });
    two.relations.push({ id: "rel-999", type: "runs_on", origin: "discovered", from_id: "ci01", to_id: "srv02" });
    const cluster = cityLayout(two.resources, [], two.relations, new Map(), two.kinds);
    expect(cluster.districts.map((d) => [d.name, d.zone])).toEqual([
      ["srv01", "pve"],
      ["srv02", "pve"],
      ["websites", "websites"],
    ]);
    expect(cluster.lots.get("ci01")?.district).toBe(cluster.districts[1]?.key);
  });
});

describe("a district that is one host", () => {
  it("is not a block in itself: its rows stay by layer", () => {
    const of = (id: string, type: ResourceType) => resource(id, type, "home");
    const city = cityLayout(
      [of("host", "host"), of("site", "website"), of("app", "container")],
      [],
      [
        { id: "1", type: "runs_on", origin: "discovered", from_id: "app", to_id: "host" },
        { id: "2", type: "runs_on", origin: "discovered", from_id: "site", to_id: "host" },
      ],
    );
    expect(city.blocks).toEqual([]);
    expect(city.lots.get("site")?.z).toBeGreaterThan(city.lots.get("host")?.z ?? Number.NaN);
  });
});
