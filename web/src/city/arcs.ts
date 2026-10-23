import { QuadraticBezierCurve3, Vector3 } from "three";

import type { Relation, Resource } from "../api/client";
import type { City } from "./layout";
import { BASE } from "./looks";

/** Relations drawn on the ground, not as arcs: what runs where, what belongs to what. */
const GROUND = new Set(["runs_on", "member_of"]);

export type ArcKind = "dim" | "normal" | "highlight" | "broken";

export interface Arc {
  curve: QuadraticBezierCurve3;
  kind: ArcKind;
}

/** The city's lines, grouped by how they are drawn; computed once per change. */
export interface ArcGroups {
  ground: QuadraticBezierCurve3[];
  curves: Record<ArcKind, QuadraticBezierCurve3[]>;
  /** Arcs with moving lights: those of the selection or focus, and broken ones. */
  highlight: Arc[];
  broken: Arc[];
}

export function classifyArcs(
  relations: readonly Relation[],
  city: City,
  byId: ReadonlyMap<string, Resource>,
  visibleIds: ReadonlySet<string>,
  selectedId: string | null,
  focusIds: ReadonlySet<string> | null,
): ArcGroups {
  const groups: ArcGroups = {
    ground: [],
    curves: { dim: [], normal: [], highlight: [], broken: [] },
    highlight: [],
    broken: [],
  };
  for (const rel of relations) {
    const a = city.lots.get(rel.from_id);
    const b = city.lots.get(rel.to_id);
    if (!a || !b || rel.from_id === rel.to_id) continue;
    if (GROUND.has(rel.type)) {
      const y = BASE + 0.03;
      const from = new Vector3(a.x, y, a.z);
      const to = new Vector3(b.x, y, b.z);
      groups.ground.push(new QuadraticBezierCurve3(from, from.clone().lerp(to, 0.5), to));
      continue;
    }
    const from = new Vector3(a.x, BASE + a.shape.h, a.z);
    const to = new Vector3(b.x, BASE + b.shape.h, b.z);
    const lift = Math.min(8, 1.2 + from.distanceTo(to) * 0.28);
    const mid = from.clone().lerp(to, 0.5);
    mid.y = Math.max(from.y, to.y) + lift;
    const highlighted = focusIds
      ? focusIds.has(rel.from_id) && focusIds.has(rel.to_id)
      : selectedId !== null && (rel.from_id === selectedId || rel.to_id === selectedId);
    const shown = visibleIds.has(rel.from_id) && visibleIds.has(rel.to_id) && focusIds === null && selectedId === null;
    const broken = byId.get(rel.to_id)?.status === "down";
    const kind: ArcKind = highlighted ? (broken ? "broken" : "highlight") : shown ? (broken ? "broken" : "normal") : "dim";
    const arc = { curve: new QuadraticBezierCurve3(from, mid, to), kind };
    groups.curves[kind].push(arc.curve);
    if (kind === "highlight") groups.highlight.push(arc);
    if (kind === "broken") groups.broken.push(arc);
  }
  return groups;
}

/**
 * Whether anything in the city moves, so frames are needed: lights on arcs, or the
 * pulsing ring of a failure that is not dimmed. Everything else is drawn on demand.
 */
export function moving(
  groups: ArcGroups,
  resources: readonly Resource[],
  shownIds: ReadonlySet<string>,
): boolean {
  return (
    groups.highlight.length > 0 ||
    groups.broken.length > 0 ||
    resources.some((r) => r.status === "down" && shownIds.has(r.id))
  );
}
