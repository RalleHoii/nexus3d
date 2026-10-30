import { type BufferGeometry, ConeGeometry, QuadraticBezierCurve3, Quaternion, TubeGeometry, Vector3 } from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import type { Relation, Resource } from "../api/client";
import type { City } from "./layout";
import { BASE } from "./looks";

/** Points along each arc. */
export const SAMPLES = 16;

/** Relations drawn on the ground, not as arcs: what runs where, what belongs to what
 * (between districts always; within one only for the selection or focus). */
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
      // Within one district the district says where it runs; drawn only for the
      // selection or focus (a host with fifty containers drew a net of fifty lines).
      const near = a.district === b.district;
      const picked = focusIds
        ? focusIds.has(rel.from_id) && focusIds.has(rel.to_id)
        : rel.from_id === selectedId || rel.to_id === selectedId;
      if (near && !picked) continue;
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

const UP = new Vector3(0, 1, 0);

/** One geometry for all arcs of a kind: a tube along each, with an arrowhead where it
 * ends (at what is needed), so direction reads without motion (maintainer: "the
 * connections are not clear"). */
export function tubes(curves: readonly QuadraticBezierCurve3[], radius: number): BufferGeometry | null {
  if (curves.length === 0) return null;
  const parts: BufferGeometry[] = [];
  const length = radius * 7;
  for (const curve of curves) {
    parts.push(new TubeGeometry(curve, SAMPLES, radius, 6, false));
    const end = curve.getPoint(1);
    const direction = end.clone().sub(curve.getPoint(0.97)).normalize();
    const cone = new ConeGeometry(radius * 2.8, length, 10);
    cone.applyQuaternion(new Quaternion().setFromUnitVectors(UP, direction));
    const centre = end.clone().addScaledVector(direction, -length / 2);
    cone.translate(centre.x, centre.y, centre.z);
    parts.push(cone);
  }
  const merged = mergeGeometries(parts);
  for (const part of parts) part.dispose();
  return merged;
}

