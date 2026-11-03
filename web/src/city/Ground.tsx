import { Edges as Outline } from "@react-three/drei";
import type { ThreeEvent } from "@react-three/fiber";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { CanvasTexture, Color, type InstancedMesh, Object3D, RepeatWrapping } from "three";

import type { SceneLook } from "../theme/themes";
import type { Block, District } from "./layout";
import { BASE } from "./looks";

/** Distance between two street lamps along a district's edge. */
const LAMP_STEP = 4.5;
const LAMP_HEIGHT = 1.1;

const streets = new Map<string, CanvasTexture>();

/** Asphalt with faint lane lines: the ground reads as streets, not as void. */
function streetTexture(base: string, line: string): CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const key = `${base}/${line}`;
  const known = streets.get(key);
  if (known) return known;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 64;
  const g = canvas.getContext("2d");
  if (!g) return null;
  g.fillStyle = base;
  g.fillRect(0, 0, 64, 64);
  g.strokeStyle = line;
  g.globalAlpha = 0.12;
  g.lineWidth = 1;
  g.strokeRect(0.5, 0.5, 63, 63);
  g.globalAlpha = 0.16;
  g.setLineDash([6, 6]);
  g.beginPath();
  g.moveTo(32, 0);
  g.lineTo(32, 64);
  g.moveTo(0, 32);
  g.lineTo(64, 32);
  g.stroke();
  const texture = new CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = RepeatWrapping;
  streets.set(key, texture);
  return texture;
}

/** The streets around the districts. Empty ground: a click clears the selection. */
export function Streets({
  scene,
  span,
  shadows,
  onClick,
  onMenu,
}: {
  scene: SceneLook;
  span: number;
  shadows: boolean;
  onClick: (e: ThreeEvent<MouseEvent>) => void;
  onMenu: (e: ThreeEvent<MouseEvent>) => void;
}) {
  const size = span * 12; // far beyond the fog: no edge on the horizon
  const map = useMemo(() => {
    const texture = streetTexture(scene.street, scene.edge);
    if (!texture) return null;
    const copy = texture.clone();
    copy.repeat.set(size / 8, size / 8);
    copy.needsUpdate = true;
    return copy;
  }, [scene.street, scene.edge, size]);
  useEffect(
    () => () => {
      map?.dispose(); // the copy, not the shared texture it was made from
    },
    [map],
  );
  return (
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.01, 0]} onClick={onClick} onContextMenu={onMenu} receiveShadow={shadows}>
      <planeGeometry args={[size, size]} />
      <meshStandardMaterial color={scene.street} map={map} roughness={0.95} metalness={0} />
    </mesh>
  );
}

/** A district: a raised block with a top in the theme's colour and an outline in the zone's. */
export function DistrictBlock({
  district,
  scene,
  outline,
  shadows,
  onClick,
  onMenu,
}: {
  district: District;
  scene: SceneLook;
  outline: string;
  shadows: boolean;
  onClick: (e: ThreeEvent<MouseEvent>) => void;
  onMenu: (e: ThreeEvent<MouseEvent>) => void;
}) {
  const w = district.maxX - district.minX;
  const d = district.maxZ - district.minZ;
  // The top takes a little of the zone's colour, so districts read as solid places.
  const top = useMemo(
    () => (scene.monochrome ? scene.district : `#${new Color(scene.district).lerp(new Color(outline), 0.14).getHexString()}`),
    [scene.district, scene.monochrome, outline],
  );
  return (
    <group position={[(district.minX + district.maxX) / 2, 0, (district.minZ + district.maxZ) / 2]}>
      <mesh position={[0, BASE / 2, 0]} onClick={onClick} onContextMenu={onMenu} receiveShadow={shadows}>
        <boxGeometry args={[w, BASE, d]} />
        {/* Sides darker than the top: the block stands up from the street. */}
        <meshStandardMaterial attach="material-0" color={scene.side} roughness={0.9} />
        <meshStandardMaterial attach="material-1" color={scene.side} roughness={0.9} />
        <meshStandardMaterial
          attach="material-2"
          color={top}
          roughness={0.85}
          transparent={scene.glass}
          opacity={scene.glass ? 0.7 : 1}
        />
        <meshStandardMaterial attach="material-3" color={scene.side} roughness={0.9} />
        <meshStandardMaterial attach="material-4" color={scene.side} roughness={0.9} />
        <meshStandardMaterial attach="material-5" color={scene.side} roughness={0.9} />
        <Outline color={outline} />
      </mesh>
    </group>
  );
}

/** A guest's block (homelab test 2026-11-03): a low plate a shade lighter than its
 * district, under the guest and what runs on it. */
export function BlockPlate({
  block,
  scene,
  outline,
  shadows,
  onClick,
  onMenu,
}: {
  block: Block;
  scene: SceneLook;
  outline: string;
  shadows: boolean;
  onClick: (e: ThreeEvent<MouseEvent>) => void;
  onMenu: (e: ThreeEvent<MouseEvent>) => void;
}) {
  const w = block.maxX - block.minX;
  const d = block.maxZ - block.minZ;
  const top = useMemo(
    () => `#${new Color(scene.district).lerp(new Color(scene.monochrome ? scene.edge : outline), 0.22).getHexString()}`,
    [scene.district, scene.edge, scene.monochrome, outline],
  );
  return (
    <mesh
      position={[(block.minX + block.maxX) / 2, BASE + PLATE / 2, (block.minZ + block.maxZ) / 2]}
      onClick={onClick}
      onContextMenu={onMenu}
      receiveShadow={shadows}
    >
      <boxGeometry args={[w, PLATE, d]} />
      <meshStandardMaterial color={top} roughness={0.85} />
      <Outline color={outline} />
    </mesh>
  );
}

/** How high a block's plate stands on its district. */
export const PLATE = 0.06;

/** Lamps along the districts' edges, two instanced meshes for all of them. */
export function StreetLamps({ districts, scene, glow }: { districts: readonly District[]; scene: SceneLook; glow: boolean }) {
  const points = useMemo(() => {
    const out: [number, number][] = [];
    for (const d of districts) {
      for (let x = d.minX + 0.4; x <= d.maxX - 0.4; x += LAMP_STEP) {
        out.push([x, d.maxZ + 0.35], [x, d.minZ - 0.35]);
      }
      for (let z = d.minZ + LAMP_STEP; z <= d.maxZ - LAMP_STEP + 0.01; z += LAMP_STEP) {
        out.push([d.minX - 0.35, z], [d.maxX + 0.35, z]);
      }
    }
    return out;
  }, [districts]);
  const posts = useRef<InstancedMesh>(null);
  const heads = useRef<InstancedMesh>(null);
  useLayoutEffect(() => {
    const o = new Object3D();
    points.forEach(([x, z], i) => {
      o.position.set(x, LAMP_HEIGHT / 2, z);
      o.updateMatrix();
      posts.current?.setMatrixAt(i, o.matrix);
      o.position.set(x, LAMP_HEIGHT + 0.06, z);
      o.updateMatrix();
      heads.current?.setMatrixAt(i, o.matrix);
    });
    for (const mesh of [posts.current, heads.current]) {
      if (!mesh) continue;
      mesh.instanceMatrix.needsUpdate = true;
      mesh.computeBoundingSphere(); // the lamps moved: culling must know where they are
    }
  }, [points]);
  if (points.length === 0) return null;
  return (
    <group>
      <instancedMesh key={`p${String(points.length)}`} ref={posts} args={[undefined, undefined, points.length]}>
        <cylinderGeometry args={[0.03, 0.04, LAMP_HEIGHT, 5]} />
        <meshStandardMaterial color={scene.side} roughness={0.6} />
      </instancedMesh>
      <instancedMesh key={`h${String(points.length)}`} ref={heads} args={[undefined, undefined, points.length]}>
        <sphereGeometry args={[0.09, 8, 6]} />
        <meshStandardMaterial color={scene.lit} emissive={scene.lit} emissiveIntensity={glow ? 2.2 : 0.2} />
      </instancedMesh>
    </group>
  );
}
