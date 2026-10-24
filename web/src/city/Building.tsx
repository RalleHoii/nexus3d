import { Edges } from "@react-three/drei";
import { type ThreeEvent, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import type { Group, Mesh } from "three";

import type { ResourceType, Status } from "../api/client";
import { CLICK_SLOP, type Point2 } from "../scene/gestures";
import type { ThemeId } from "../theme/themes";
import { LOT, type Lot } from "./layout";
import { BASE, lookOf, type Part, partsOf } from "./looks";

const RISE_SECONDS = 0.8;
/** Largest ring radius: the selection ring (+0.38) and a pulsing "down" ring stay
 * inside half a lot. */
export const RING_MAX = LOT / 2 - 0.4;

function Geometry({ part }: { part: Part }) {
  switch (part.kind) {
    case "box":
      return <boxGeometry args={part.args as [number, number, number]} />;
    case "cylinder":
      return <cylinderGeometry args={part.args as [number, number, number, number]} />;
    case "cone":
      return <coneGeometry args={part.args as [number, number, number, number, boolean]} />;
    default:
      return <sphereGeometry args={part.args as [number, number, number]} />;
  }
}

/** A red ring around a building that is down; it pulses unless motion is reduced. */
function Ring({ radius, color, animate }: { radius: number; color: string; animate: boolean }) {
  const ref = useRef<Mesh>(null);
  useFrame(({ clock }) => {
    if (!animate || !ref.current) return;
    const s = 1 + 0.12 * Math.sin(clock.elapsedTime * 3);
    ref.current.scale.set(s, s, 1);
  });
  return (
    <mesh ref={ref} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.02, 0]}>
      <ringGeometry args={[radius, radius + 0.14, 40]} />
      <meshBasicMaterial color={color} transparent opacity={0.9} />
    </mesh>
  );
}

export function Building({
  id,
  type,
  status,
  lot,
  theme,
  dimmed,
  selected,
  hovered,
  ember,
  animate,
  rise = null,
  shadows = false,
  load = null,
  loadColors = null,
  onSelect,
  onHover,
  onMenu,
  onPress,
  onRelease,
}: {
  id: string;
  type: ResourceType;
  status: Status;
  lot: Lot;
  theme: ThemeId;
  dimmed: boolean;
  selected: boolean;
  hovered: boolean;
  ember: string;
  animate: boolean;
  /** Seconds to wait before rising out of the ground; null: stand at once. */
  rise?: number | null;
  /** Cast and take shadows (full effects). */
  shadows?: boolean;
  /** The share of its host's CPU in use (0 to 1); null: no source reports it. */
  load?: number | null;
  /** The column's colours: in use, and from 85 % (apart from status and selection). */
  loadColors?: { normal: string; hot: string } | null;
  onSelect: (id: string) => void;
  onHover: (id: string | null) => void;
  onMenu?: (id: string, at: Point2) => void;
  onPress?: (id: string, at: Point2) => void;
  onRelease?: (id: string) => void;
}) {
  const { w, d, h } = lot.shape;
  const parts = useMemo(() => partsOf(type, w, d, h), [type, w, d, h]);
  const look = useMemo(() => lookOf(theme, status), [theme, status]);
  const opacity = dimmed ? Math.min(look.opacity, 0.15) : look.opacity;
  // Rings stay on their own lot, also when they pulse (review of the city upgrade).
  const radius = Math.min(Math.max(w, d) * 0.62, RING_MAX);
  const body = useRef<Group>(null);
  const born = useRef<number | null>(null);
  // Rises once when it first appears; afterwards it simply stands.
  useFrame(({ clock, invalidate }) => {
    if (rise === null || !body.current) return;
    born.current ??= clock.elapsedTime + rise;
    const t = Math.min(1, Math.max(0, (clock.elapsedTime - born.current) / RISE_SECONDS));
    const eased = 1 - (1 - t) ** 3;
    body.current.scale.y = Math.max(0.001, eased);
    if (t < 1) invalidate();
  });
  return (
    <group
      position={[lot.x, BASE, lot.z]}
      userData={{ resourceId: id }}
      onClick={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation();
        if (e.delta <= CLICK_SLOP) onSelect(id); // an orbit that ends here is no click
      }}
      onPointerOver={(e: ThreeEvent<PointerEvent>) => {
        e.stopPropagation();
        onHover(id);
      }}
      onPointerOut={() => {
        onHover(null);
      }}
      onContextMenu={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation();
        onMenu?.(id, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
      }}
      onPointerDown={(e: ThreeEvent<PointerEvent>) => {
        if (e.button !== 0) return;
        e.stopPropagation();
        onPress?.(id, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
      }}
      onPointerUp={() => {
        onRelease?.(id);
      }}
    >
      <group ref={body} scale={[1, rise === null ? 1 : 0.001, 1]}>
      {/* The whole footprint answers the pointer: a gate's opening, a slim mast. Not
          drawn: picking does not look at visibility. */}
      <mesh position={[0, h / 2, 0]} visible={false}>
        <boxGeometry args={[w, h, d]} />
      </mesh>
      {parts.map((part, i) => {
        const detail = part.accent === true || part.plain === true;
        const emissiveMap = detail || part.kind !== "box" ? null : look.windows;
        const map = detail ? null : look.hatch;
        const lit = part.accent === true && status === "healthy";
        // three.js compiles a material for "transparent" and for having a map or not;
        // a change of either needs a new material, or the old shader stays.
        const program = `${opacity < 1 ? "see-through" : "solid"}-${map ? "map" : ""}-${emissiveMap ? "windows" : ""}`;
        return (
        <mesh key={i} position={part.position} castShadow={shadows && opacity >= 1} receiveShadow={shadows}>
          <Geometry part={part} />
          <meshStandardMaterial
            key={program}
            color={lit ? look.emissive : look.body}
            emissive={look.emissive}
            // Accents shine (and glow with effects in the night themes); plain details do not.
            // Windows light the towers; round bodies without windows only shimmer.
            emissiveIntensity={
              lit ? (look.glow > 0 ? 2.4 : 0.9) : part.plain ? 0 : (hovered ? look.glow + 0.3 : look.glow) * (emissiveMap || status !== "healthy" ? 1 : 0.15)
            }
            emissiveMap={emissiveMap}
            map={map}
            transparent={opacity < 1}
            opacity={opacity}
            depthWrite={opacity >= 1}
            roughness={0.75}
            metalness={0.05}
          />
          {detail ? null : (
            <Edges
              key={dimmed ? "dim" : "lit"}
              color={selected ? ember : look.edge}
              transparent={dimmed}
              opacity={dimmed ? 0.12 : 1}
            />
          )}
        </mesh>
        );
      })}
      {load === null || loadColors === null ? null : (
        // A column of light on the front: how much of its host's CPU it uses now.
        <group position={[0, 0, d / 2 + 0.04]}>
          <mesh position={[0, h / 2, 0]}>
            <boxGeometry args={[0.34, h, 0.04]} />
            <meshBasicMaterial color={look.edge} transparent opacity={dimmed ? 0.05 : 0.35} depthWrite={false} />
          </mesh>
          {/* Scaled, not rebuilt, when the load changes (every 15 s). */}
          <mesh position={[0, (h * Math.max(load, 0.02)) / 2, 0.01]} scale={[1, h * Math.max(load, 0.02), 1]}>
            <boxGeometry args={[0.34, 1, 0.05]} />
            <meshBasicMaterial
              key={dimmed ? "see-through" : "solid"}
              color={load >= 0.85 ? loadColors.hot : loadColors.normal}
              transparent={dimmed}
              opacity={dimmed ? 0.15 : 1}
              toneMapped={false}
            />
          </mesh>
        </group>
      )}
      </group>
      {look.ring && !dimmed ? <Ring radius={radius} color={look.ring} animate={animate} /> : null}
      {selected ? (
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.03, 0]}>
          <ringGeometry args={[radius + 0.25, radius + 0.38, 48]} />
          <meshBasicMaterial color={ember} />
        </mesh>
      ) : null}
    </group>
  );
}
