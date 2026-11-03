import { describe, expect, it } from "vitest";

import type { Relation, Resource, ResourceType, Status } from "../api/client";
import { QuadraticBezierCurve3, Vector3 } from "three";

import { classifyArcs, moving, tubes } from "./arcs";
import { cityLayout } from "./layout";

function resource(id: string, type: ResourceType, status: Status = "healthy"): Resource {
  return {
    id,
    source_id: "s",
    external_id: id,
    type,
    name: id,
    zone: null,
    attributes: {},
    status,
    stale: false,
    simulated: false,
    flapping: false, unconfirmed: false,
    last_seen_at: "2026-01-01T00:00:00Z",
  };
}

function relation(from: string, to: string, type: Relation["type"]): Relation {
  return { id: `${from}-${to}`, from_id: from, to_id: to, type, origin: "discovered" };
}

const resources = [resource("app", "service"), resource("db", "database"), resource("box", "host"), resource("lone", "device")];
const relations = [relation("app", "db", "depends_on"), relation("app", "box", "runs_on")];
const city = cityLayout(resources);
const byId = new Map(resources.map((r) => [r.id, r]));
const all = new Set(resources.map((r) => r.id));

describe("what moves in the city (review M8b #3)", () => {
  it("is still while nothing is selected and nothing is down", () => {
    const groups = classifyArcs(relations, city, byId, all, null, null);
    expect(groups.curves.normal).toHaveLength(1);
    expect(moving(groups, resources, all)).toBe(false);
  });


  it("is still when the selection has no arcs", () => {
    expect(moving(classifyArcs(relations, city, byId, all, "lone", null), resources, all)).toBe(false);
    // A building on the ground only (runs on) has no lights either.
    expect(moving(classifyArcs(relations, city, byId, all, "box", null), resources, all)).toBe(false);
  });

  it("moves for the arcs of the selection and for a failure that is shown", () => {
    expect(moving(classifyArcs(relations, city, byId, all, "app", null), resources, all)).toBe(true);
    const down = resources.map((r) => (r.id === "lone" ? { ...r, status: "down" as const } : r));
    const groups = classifyArcs(relations, city, byId, all, null, null);
    expect(moving(groups, down, all)).toBe(true);
    // Dimmed by a filter: no ring, nothing moves.
    expect(moving(groups, down, new Set(["app", "db"]))).toBe(false);
  });
});

describe("lines on the ground", () => {
  it("are drawn within a district only for the selection, between districts always", () => {
    // Same district (no zone, one source): the district says where it runs.
    expect(classifyArcs(relations, city, byId, all, null, null).ground).toHaveLength(0);
    expect(classifyArcs(relations, city, byId, all, "app", null).ground).toHaveLength(1);
    expect(classifyArcs(relations, city, byId, all, null, new Set(["app", "box"])).ground).toHaveLength(1);
    // A VM in one zone that runs on a host in another: always shown.
    const apart = [{ ...resource("vm", "vm"), zone: "lab" }, { ...resource("node", "host"), zone: "rack" }];
    const apartCity = cityLayout(apart);
    const lines = classifyArcs(
      [relation("vm", "node", "runs_on")], apartCity, new Map(apart.map((r) => [r.id, r])),
      new Set(["vm", "node"]), null, null,
    );  
    expect(lines.ground).toHaveLength(1);
  });
});

describe("tubes", () => {
  it("draws every arc as a tube with an arrowhead ending at what is needed", () => {
    const curve = new QuadraticBezierCurve3(new Vector3(0, 1, 0), new Vector3(2, 5, 0), new Vector3(4, 1, 0));
    expect(tubes([], 0.05)).toBeNull();
    const geometry = tubes([curve], 0.05);
    const position = geometry?.getAttribute("position");
    if (!position) throw new Error("no geometry");
    const end = curve.getPoint(1);
    const direction = end.clone().sub(curve.getPoint(0.97)).normalize();
    const points = Array.from({ length: position.count }, (_, i) => new Vector3().fromBufferAttribute(position, i));
    // The cone's tip is exactly at the end (a tube has no vertex on its axis)...
    expect(points.some((p) => p.distanceTo(end) < 1e-6)).toBe(true);
    // ...and its base lies behind it along the arc, wider than the tube.
    const base = end.clone().addScaledVector(direction, -0.05 * 7);
    const ring = points.filter((p) => Math.abs(p.distanceTo(base) - 0.05 * 2.8) < 1e-4);
    expect(ring.length).toBeGreaterThan(8);
  });
});
