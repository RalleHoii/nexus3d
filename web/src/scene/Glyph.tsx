import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import {
  BoxGeometry,
  type BufferGeometry,
  ConeGeometry,
  CylinderGeometry,
  IcosahedronGeometry,
  type Mesh,
  OctahedronGeometry,
  TorusGeometry,
} from "three";

import type { ResourceType, Status } from "../api/client";
import type { Palette } from "./palette";

export const NODE_Y = 0.6;

/** Shape encodes the resource type; colour and material style encode status. */
function createGeometry(type: ResourceType): BufferGeometry {
  switch (type) {
    case "host":
      return new BoxGeometry(1.5, 0.4, 1.1);
    case "vm":
      return new BoxGeometry(0.95, 0.65, 0.95);
    case "container":
      return new BoxGeometry(0.75, 0.75, 0.75);
    case "service":
      return new CylinderGeometry(0.42, 0.42, 0.8, 6);
    case "website":
      return new OctahedronGeometry(0.55);
    case "database":
      return new CylinderGeometry(0.45, 0.45, 0.75, 24);
    case "proxy":
      return new ConeGeometry(0.55, 0.95, 4);
    case "network":
      return new TorusGeometry(0.45, 0.12, 10, 32);
    case "dns_record":
      return new IcosahedronGeometry(0.38, 0);
    case "certificate":
      return new BoxGeometry(0.85, 0.1, 0.62);
    case "device":
      return new BoxGeometry(1.0, 0.22, 0.6); // flat like a router or switch
  }
}

// One geometry per type, shared by all glyphs (they are never disposed).
const geometries = new Map<ResourceType, BufferGeometry>();

function geometryFor(type: ResourceType): BufferGeometry {
  let geometry = geometries.get(type);
  if (!geometry) {
    geometry = createGeometry(type);
    geometries.set(type, geometry);
  }
  return geometry;
}

export function Glyph({
  id,
  type,
  status,
  position,
  dimmed,
  selected,
  hovered,
  palette,
  animate,
  onSelect,
  onHover,
  onMenu,
  onPress,
  onRelease,
}: {
  id: string;
  type: ResourceType;
  status: Status;
  position: [number, number, number];
  dimmed: boolean;
  selected: boolean;
  hovered: boolean;
  palette: Palette;
  animate: boolean;
  onSelect: (id: string) => void;
  onHover: (id: string | null) => void;
  /** Right click (or a long press): the resource's actions at that point. */
  onMenu?: (id: string, at: { x: number; y: number }) => void;
  /** Left button down on it: may start dragging a connection. */
  onPress?: (id: string, at: { x: number; y: number }) => void;
  /** A button released over it: may end a connection. */
  onRelease?: (id: string) => void;
}) {
  const mesh = useRef<Mesh>(null);

  useFrame(({ clock }) => {
    if (!mesh.current) return;
    const pulse = animate && status === "down" && !dimmed;
    const scale = pulse ? 1 + 0.08 * Math.sin(clock.elapsedTime * 4) : 1;
    mesh.current.scale.setScalar(scale);
  });

  const color = palette.status[status];
  const opacity = dimmed ? 0.12 : 1;

  return (
    <group position={position}>
      <mesh
        ref={mesh}
        geometry={geometryFor(type)}
        rotation={type === "network" ? [Math.PI / 2, 0, 0] : [0, 0, 0]}
        onClick={(e) => {
          e.stopPropagation();
          onSelect(id);
        }}
        onContextMenu={(e) => {
          e.stopPropagation();
          onMenu?.(id, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          onHover(id);
        }}
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          e.stopPropagation();
          onPress?.(id, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
        }}
        onPointerUp={(e) => {
          e.stopPropagation();
          onRelease?.(id);
        }}
        onPointerOut={() => {
          onHover(null);
        }}
      >
        <meshStandardMaterial
          color={color}
          emissive={status === "healthy" || status === "unknown" || status === "none" ? "#000000" : color}
          emissiveIntensity={0.35}
          roughness={0.55}
          metalness={0.1}
          wireframe={status === "unknown"}
          // Always transparent: toggling `transparent` at runtime would need a shader
          // recompile (three bakes OPAQUE into the program), so only opacity varies.
          transparent
          depthWrite={!dimmed}
          opacity={opacity}
        />
      </mesh>
      {status === "down" && (
        // Non-motion cue for "down" (ADR 0007): a status ring, also with reduced motion.
        <mesh position={[0, -NODE_Y + 0.05, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[0.62, 0.74, 4, 1, Math.PI / 4]} />
          <meshBasicMaterial color={color} transparent opacity={opacity} />
        </mesh>
      )}
      {(selected || hovered) && (
        <mesh position={[0, -NODE_Y + 0.06, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[0.85, selected ? 1.0 : 0.92, 48]} />
          <meshBasicMaterial color={selected ? palette.ember : palette.faint} />
        </mesh>
      )}
    </group>
  );
}
