import { describe, expect, it } from "vitest";

import type { Relation, Resource, ResourceType, Status } from "../api/client";
import { classifyArcs, moving } from "./arcs";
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
    expect(groups.ground).toHaveLength(1);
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
