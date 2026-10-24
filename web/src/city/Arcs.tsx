import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import { type BufferAttribute, type QuadraticBezierCurve3, Vector3 } from "three";

import { type Arc, type ArcGroups, SAMPLES, tubes } from "./arcs";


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

/** Where the curves run, so an unchanged set keeps its geometry: the topology is
 * fetched again every 15 s and a click changes only some kinds (review of the city). */
function signature(curves: readonly QuadraticBezierCurve3[]): string {
  return curves.map((c) => [c.v0, c.v1, c.v2].map((v) => `${v.x.toFixed(3)},${v.y.toFixed(3)},${v.z.toFixed(3)}`).join(" ")).join(";");
}

function Tubes({ curves, color, opacity, radius }: { curves: QuadraticBezierCurve3[]; color: string; opacity: number; radius: number }) {
  const key = signature(curves);
  // Rebuilt when the curves run elsewhere, not when an equal list arrives.
  const geometry = useMemo(() => tubes(curves, radius), [key, radius]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(
    () => () => {
      geometry?.dispose();
    },
    [geometry],
  );
  if (!geometry) return null;
  return (
    <mesh geometry={geometry} frustumCulled={false}>
      <meshBasicMaterial color={color} transparent={opacity < 1} opacity={opacity} depthWrite={opacity >= 1} />
    </mesh>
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

export interface ArcColors {
  normal: string;
  dim: string;
  highlight: string;
  broken: string;
  ground: string;
}

/** The lines of the city; `groups` is memoised by the caller, so buffers are built once per change. */
export function Arcs({ groups, colors, animate }: { groups: ArcGroups; colors: ArcColors; animate: boolean }) {
  const { curves } = groups;
  return (
    <>
      <Lines curves={groups.ground} color={colors.ground} opacity={0.75} />
      <Lines curves={curves.dim} color={colors.dim} opacity={0.12} />
      {/* Solid, so they sort with the buildings (transparent ones did not). */}
      <Tubes curves={curves.normal} color={colors.normal} opacity={1} radius={0.045} />
      <Tubes curves={curves.highlight} color={colors.highlight} opacity={1} radius={0.075} />
      <Tubes curves={curves.broken} color={colors.broken} opacity={1} radius={0.075} />
      {animate ? (
        <>
          {/* Only what needs attention moves: a quiet city is drawn only on demand. */}
          <Flow arcs={groups.highlight} color={colors.highlight} size={0.22} speed={0.18} />
          <Flow arcs={groups.broken} color={colors.broken} size={0.3} speed={0.05} />
        </>
      ) : null}
    </>
  );
}
