import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import { type BufferAttribute, QuadraticBezierCurve3, Vector3 } from "three";

import type { Relation, Resource } from "../api/client";
import { BASE } from "./looks";
import type { City } from "./layout";

const SAMPLES = 16;
/** Relations drawn on the ground, not as arcs: what runs where, what belongs to what. */
const GROUND = new Set(["runs_on", "member_of"]);

type Kind = "dim" | "normal" | "highlight" | "broken";

interface Arc {
  curve: QuadraticBezierCurve3;
  kind: Kind;
}

function segments(curves: readonly QuadraticBezierCurve3[]): Float32Array {
  const out = new Float32Array(curves.length * SAMPLES * 6);
  let i = 0;
  for (const curve of curves) {
    const points = curve.getPoints(SAMPLES);
    for (let k = 0; k < SAMPLES; k++) {
      const a = points[k];
      const b = points[k + 1];
      if (!a || !b) continue;
      out.set([a.x, a.y, a.z, b.x, b.y, b.z], i);
      i += 6;
    }
  }
  return out;
}

function Lines({ curves, color, opacity }: { curves: QuadraticBezierCurve3[]; color: string; opacity: number }) {
  const positions = useMemo(() => segments(curves), [curves]);
  if (curves.length === 0) return null;
  return (
    <lineSegments key={positions.length} frustumCulled={false}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <lineBasicMaterial color={color} transparent opacity={opacity} />
    </lineSegments>
  );
}

/** Lights moving along the arcs towards the dependency; slow and red where it is down. */
function Flow({ arcs, color, size, speed }: { arcs: Arc[]; color: string; size: number; speed: number }) {
  const positions = useMemo(() => new Float32Array(arcs.length * 2 * 3), [arcs]);
  const attribute = useRef<BufferAttribute>(null);
  const v = useMemo(() => new Vector3(), []);
  useFrame(({ clock }) => {
    const t = clock.elapsedTime * speed;
    arcs.forEach((arc, i) => {
      for (let k = 0; k < 2; k++) {
        arc.curve.getPoint((t + k * 0.5 + i * 0.137) % 1, v);
        positions.set([v.x, v.y, v.z], (i * 2 + k) * 3);
      }
    });
    if (attribute.current) attribute.current.needsUpdate = true;
  });
  if (arcs.length === 0) return null;
  return (
    <points key={positions.length} frustumCulled={false}>
      <bufferGeometry>
        <bufferAttribute ref={attribute} attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial color={color} size={size} sizeAttenuation transparent opacity={0.95} />
    </points>
  );
}

export function Arcs({
  relations,
  city,
  byId,
  visibleIds,
  selectedId,
  focusIds,
  colors,
  animate,
}: {
  relations: readonly Relation[];
  city: City;
  byId: ReadonlyMap<string, Resource>;
  visibleIds: ReadonlySet<string>;
  selectedId: string | null;
  focusIds: ReadonlySet<string> | null;
  colors: { normal: string; dim: string; highlight: string; broken: string; ground: string };
  animate: boolean;
}) {
  const { arcs, ground } = useMemo(() => {
    const arcs: Arc[] = [];
    const ground: QuadraticBezierCurve3[] = [];
    for (const rel of relations) {
      const a = city.lots.get(rel.from_id);
      const b = city.lots.get(rel.to_id);
      if (!a || !b || rel.from_id === rel.to_id) continue;
      if (GROUND.has(rel.type)) {
        const y = BASE + 0.03;
        const from = new Vector3(a.x, y, a.z);
        const to = new Vector3(b.x, y, b.z);
        ground.push(new QuadraticBezierCurve3(from, from.clone().lerp(to, 0.5), to));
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
      const kind: Kind = highlighted ? (broken ? "broken" : "highlight") : shown ? (broken ? "broken" : "normal") : "dim";
      arcs.push({ curve: new QuadraticBezierCurve3(from, mid, to), kind });
    }
    return { arcs, ground };
  }, [relations, city, byId, visibleIds, selectedId, focusIds]);

  const of = (kind: Kind) => arcs.filter((a) => a.kind === kind);
  const curves = (kind: Kind) => of(kind).map((a) => a.curve);
  return (
    <>
      <Lines curves={ground} color={colors.ground} opacity={0.5} />
      <Lines curves={curves("dim")} color={colors.dim} opacity={0.1} />
      <Lines curves={curves("normal")} color={colors.normal} opacity={0.4} />
      <Lines curves={curves("highlight")} color={colors.highlight} opacity={0.95} />
      <Lines curves={curves("broken")} color={colors.broken} opacity={0.9} />
      {animate ? (
        <>
          {/* Only what needs attention moves: a quiet city is drawn only on demand. */}
          <Flow arcs={of("highlight")} color={colors.highlight} size={0.22} speed={0.18} />
          <Flow arcs={of("broken")} color={colors.broken} size={0.3} speed={0.05} />
        </>
      ) : null}
    </>
  );
}
