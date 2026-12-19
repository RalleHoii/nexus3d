import { Edges as Outline, OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Vector3 } from "three";

import type { Relation, Resource, Topology } from "../api/client";
import { computeLayout, type Layout, type Point } from "../topology/layout";
import { StatusIcon } from "../ui/StatusIcon";
import { Glyph, NODE_Y } from "./Glyph";
import { THEMES } from "../theme/themes";
import { useThemeId } from "../theme/useTheme";
import { type Anchor, Animator, CameraRig,
  FocusRig, DragLine, LabelLayer, LabelProjector, TestProbe } from "./common";
import { CLICK_SLOP, type Drag, type Point2, useRightClick } from "./gestures";
import { type Palette, paletteOf } from "./palette";
import { useNames } from "../topology/names";
import { useSources } from "../api/queries";

const NO_COLORS: ReadonlyMap<string, string> = new Map();
const NO_ZONES: readonly string[] = [];

/** Show every label for small inventories; otherwise only hovered/selected ones. */
const ALL_LABELS_UP_TO = 40;

function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function Zones({ layout, palette, colors, onMenu }: {
  layout: Layout;
  palette: Palette;
  /** Colours of zones declared with one (ADR 0017). */
  colors: ReadonlyMap<string, string>;
  onMenu?: (zone: string | null, at: { x: number; y: number }) => void;
}) {
  return (
    <>
      {layout.zones.map((zone) => {
        const width = zone.maxX - zone.minX;
        const depth = zone.maxZ - zone.minZ;
        const cx = (zone.minX + zone.maxX) / 2;
        const cz = (zone.minZ + zone.maxZ) / 2;
        return (
          <group key={zone.key}>
            <mesh
              position={[cx, -0.05, cz]}
              onContextMenu={(e) => {
                e.stopPropagation();
                onMenu?.(zone.zone, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
              }}
            >
              <boxGeometry args={[width, 0.1, depth]} />
              <meshStandardMaterial color={palette.plate} roughness={0.9} />
              <Outline color={(zone.zone && colors.get(zone.zone)) || palette.faint} />
            </mesh>
          </group>
        );
      })}
      {layout.blocks.map((block) => (
        // A guest and what runs on it, as in the city: a thin outline on the plate.
        <mesh
          key={block.key}
          position={[(block.minX + block.maxX) / 2, 0.01, (block.minZ + block.maxZ) / 2]}
          raycast={() => null}
        >
          <boxGeometry args={[block.maxX - block.minX, 0.02, block.maxZ - block.minZ]} />
          <meshBasicMaterial transparent opacity={0} depthWrite={false} />
          <Outline color={palette.faint} />
        </mesh>
      ))}
    </>
  );
}

type Segment = [Point, Point];

function Lines({ segments, color, opacity }: { segments: Segment[]; color: string; opacity: number }) {
  const positions = useMemo(() => {
    const array = new Float32Array(segments.length * 6);
    segments.forEach(([a, b], i) => {
      array.set([a.x, NODE_Y, a.z, b.x, NODE_Y, b.z], i * 6);
    });
    return array;
  }, [segments]);
  if (segments.length === 0) return null;
  return (
    <lineSegments key={positions.length} frustumCulled={false}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <lineBasicMaterial color={color} transparent opacity={opacity} />
    </lineSegments>
  );
}

function Edges({ relations, layout, visibleIds, selectedId, focusIds, palette }: {
  relations: readonly Relation[];
  layout: Layout;
  visibleIds: ReadonlySet<string>;
  selectedId: string | null;
  focusIds: ReadonlySet<string> | null;
  palette: Palette;
}) {
  const groups = useMemo(() => {
    const normal: Segment[] = [];
    const dim: Segment[] = [];
    const highlight: Segment[] = [];
    for (const rel of relations) {
      const a = layout.positions.get(rel.from_id);
      const b = layout.positions.get(rel.to_id);
      if (!a || !b) continue;
      const highlighted = focusIds
        ? focusIds.has(rel.from_id) && focusIds.has(rel.to_id)
        : selectedId !== null && (rel.from_id === selectedId || rel.to_id === selectedId);
      if (highlighted) {
        highlight.push([a, b]);
      } else if (
        visibleIds.has(rel.from_id) &&
        visibleIds.has(rel.to_id) &&
        selectedId === null &&
        focusIds === null
      ) {
        normal.push([a, b]);
      } else {
        dim.push([a, b]);
      }
    }
    return { normal, dim, highlight };
  }, [relations, layout, visibleIds, selectedId, focusIds]);

  return (
    <>
      <Lines segments={groups.dim} color={palette.faint} opacity={0.12} />
      <Lines segments={groups.normal} color={palette.steel} opacity={0.35} />
      <Lines segments={groups.highlight} color={palette.ember} opacity={0.95} />
    </>
  );
}

/** Neighbours in a row get alternating label heights so names do not collide. */
function labelY(point: Point): number {
  return NODE_Y + 0.8 + (point.slot % 2) * 0.6;
}

function LabelChip({ resource }: { resource: Resource }) {
  const names = useNames();
  return (
    <span className="flex max-w-[9rem] items-center gap-1 whitespace-nowrap rounded border border-line bg-bg/80 px-1.5 py-0.5 text-[10px] text-fg">
      <StatusIcon status={resource.status} className="h-2.5 w-2.5" />
      <span className="truncate">{names.shown(resource)}</span>
    </span>
  );
}

export default function TopologyScene({
  topology,
  visibleIds,
  selectedId,
  onSelect,
  onResourceMenu,
  onZoneMenu,
  fitToken = 0,
  frameloop = "demand",
  focusIds = null,
  canConnectFrom,
  onConnectDrag,
  zoneColors = NO_COLORS,
  declaredZones = NO_ZONES,
}: {
  topology: Topology;
  visibleIds: ReadonlySet<string>;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onResourceMenu?: (id: string, at: Point2) => void;
  /** `null`: the floor outside any zone. */
  onZoneMenu?: (zone: string | null, at: Point2) => void;
  fitToken?: number;
  /** Resources of a focused incident: everything else is dimmed, their edges highlighted. */
  focusIds?: ReadonlySet<string> | null;
  /** "always" renders continuously (performance harness only). */
  frameloop?: "demand" | "always";
  /** Whether a connection can be dragged from this resource (declared by hand). */
  canConnectFrom?: (id: string) => boolean;
  /** A connection was dragged from one resource onto another. */
  onConnectDrag?: (fromId: string, toId: string) => void;
  zoneColors?: ReadonlyMap<string, string>;
  /** Zones declared as objects: drawn also while empty. */
  declaredZones?: readonly string[];
}) {
  const themeId = useThemeId();
  const palette = useMemo(() => paletteOf(themeId), [themeId]);
  const animate = useMemo(() => !prefersReducedMotion(), []);
  const shownIds = focusIds ?? visibleIds;
  // Resources without a zone are grouped by their source, as in the city.
  const sources = useSources().data;
  const sourceNames = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s.name])), [sources]);
  const sourceKinds = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s.kind])), [sources]);
  const layout = useMemo(
    () => computeLayout(topology.resources, declaredZones, topology.relations, sourceNames, sourceKinds),
    [topology.resources, declaredZones, topology.relations, sourceNames, sourceKinds],
  );
  const bounds = useMemo(
    () => ({ width: layout.width, depth: layout.depth, height: 2, empty: layout.positions.size === 0 }),
    [layout],
  );
  const locate = useCallback(
    (id: string) => {
      const p = layout.positions.get(id);
      return p ? new Vector3(p.x, NODE_Y, p.z) : null;
    },
    [layout],
  );
  const selectedAt = useMemo(() => (selectedId ? locate(selectedId) : null), [selectedId, locate]);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const rightClick = useRightClick();
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const controlsRef = useRef<{ enabled: boolean } | null>(null);
  // Pressing on a resource declared by hand starts a connection; the camera holds
  // still until the button comes up anywhere.
  const press = onConnectDrag && canConnectFrom
    ? (id: string, at: Point2) => {
        if (!canConnectFrom(id)) return;
        const next = { fromId: id, start: at, moved: false };
        dragRef.current = next;
        setDrag(next);
        if (controlsRef.current) controlsRef.current.enabled = false;
      }
    : undefined;
  useEffect(() => {
    if (!drag) return;
    const onMove = (event: PointerEvent) => {
      const d = dragRef.current;
      if (d && !d.moved && Math.hypot(event.clientX - d.start.x, event.clientY - d.start.y) > CLICK_SLOP) {
        dragRef.current = { ...d, moved: true };
        setDrag(dragRef.current);
      }
    };
    const onUp = () => {
      // After the glyph's own pointerup (which may end the drag on it).
      setTimeout(() => {
        dragRef.current = null;
        setDrag(null);
        if (controlsRef.current) controlsRef.current.enabled = true;
      }, 0);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [drag]);
  const release = (id: string) => {
    const d = dragRef.current;
    if (d?.moved && d.fromId !== id) onConnectDrag?.(d.fromId, id);
  };
  const resourceMenu = onResourceMenu
    ? (id: string, at: Point2) => {
        rightClick.open(() => {
          onResourceMenu(id, at);
        });
      }
    : undefined;
  const zoneMenu = onZoneMenu
    ? (zone: string | null, at: Point2) => {
        rightClick.open(() => {
          onZoneMenu(zone, at);
        });
      }
    : undefined;

  useEffect(() => {
    document.body.style.cursor = hoveredId ? "pointer" : "";
    return () => {
      document.body.style.cursor = "";
    };
  }, [hoveredId]);

  const showAllLabels = topology.resources.length <= ALL_LABELS_UP_TO;
  const focusId = hoveredId ?? selectedId;
  const focus = topology.resources.find((r) => r.id === focusId);
  const elements = useRef(new Map<string, HTMLElement>());

  const resources = topology.resources;
  const anchors = useMemo(() => {
    const result: Anchor[] = layout.zones.map((zone) => ({
      key: `zone:${zone.key}`,
      x: zone.minX + 0.2,
      y: 0.02,
      z: zone.maxZ - 0.2,
      centered: false,
      dimmed: false,
      content: (
        <span className="mono-label flex items-center gap-1.5 pt-1 text-faint">
          {zone.zone && zoneColors.get(zone.zone) ? (
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: zoneColors.get(zone.zone) }} />
          ) : null}
          {zone.name}
        </span>
      ),
    }));
    // A guest's name on its frame, as in the city (live test 2026-12-19): another corner
    // where a neighbour's label is in the way.
    for (const b of layout.blocks) {
      result.push({
        key: `block:${b.key}`,
        x: b.minX + 0.15,
        y: 0.03,
        z: b.maxZ - 0.15,
        centered: false,
        dimmed: false,
        priority: 85,
        alternatives: [
          { x: b.maxX - 2, y: 0.03, z: b.maxZ - 0.15 },
          { x: b.minX + 0.15, y: 0.03, z: b.minZ + 0.5 },
          { x: b.maxX - 2, y: 0.03, z: b.minZ + 0.5 },
        ],
        content: (
          <span className="mono-label inline-block rounded-sm bg-raised/85 px-1 normal-case text-muted">{b.name}</span>
        ),
      });
    }
    const labelled = showAllLabels ? resources : focus ? [focus] : [];
    for (const r of labelled) {
      const p = layout.positions.get(r.id);
      if (!p) continue;
      result.push({
        key: `resource:${r.id}`,
        x: p.x,
        y: labelY(p),
        z: p.z,
        centered: true,
        dimmed: !shownIds.has(r.id),
        content: <LabelChip resource={r} />,
      });
    }
    return result;
  }, [layout, resources, showAllLabels, focus, shownIds, zoneColors]);

  return (
    <div className="relative h-full w-full" {...rightClick.handlers}>
      <Canvas
        frameloop={frameloop}
        camera={{ position: [0, 20, 16], fov: 35, near: 0.1, far: 5000 }}
        dpr={[1, 2]}
        onPointerMissed={(event) => {
          if (event.type === "contextmenu") zoneMenu?.(null, { x: event.clientX, y: event.clientY });
          else onSelect(null);
        }}
        style={{ background: palette.bg }}
        aria-label="3D topology"
      >
        {/* Light themes need more light: the plates are paper, not night. */}
        <ambientLight intensity={THEMES[themeId].light ? 1.6 : 0.55} />
        <directionalLight position={[8, 14, 10]} intensity={THEMES[themeId].light ? 1.2 : 1.1} />
        <directionalLight position={[-10, 6, -6]} intensity={0.3} color={palette.steel} />
        <Zones layout={layout} palette={palette} colors={zoneColors} onMenu={zoneMenu} />
        {drag ? (
          <DragLine key={drag.fromId} start={locate(drag.fromId)} floor={NODE_Y} moved={drag.moved} color={palette.ember} />
        ) : null}
        <Edges
          relations={topology.relations}
          layout={layout}
          visibleIds={visibleIds}
          selectedId={selectedId}
          focusIds={focusIds}
          palette={palette}
        />
        {topology.resources.map((r) => {
          const p = layout.positions.get(r.id);
          if (!p) return null;
          return (
            <Glyph
              key={r.id}
              id={r.id}
              type={r.type}
              status={r.status}
              position={[p.x, NODE_Y, p.z]}
              dimmed={!shownIds.has(r.id)}
              selected={r.id === selectedId}
              hovered={r.id === hoveredId}
              palette={palette}
              animate={animate}
              onSelect={(id) => {
                // The click that ends a drag is not a selection.
                if (!dragRef.current?.moved) onSelect(id);
              }}
              onHover={setHoveredId}
              onMenu={resourceMenu}
              onPress={press}
              onRelease={release}
            />
          );
        })}
        <OrbitControls
          ref={controlsRef as never}
          makeDefault
          enableDamping
          maxPolarAngle={Math.PI / 2.3}
          minDistance={6}
        />
        <CameraRig bounds={bounds} fitToken={fitToken} />
        <FocusRig id={selectedAt ? selectedId : null} target={selectedAt} animate={animate} />
        <Animator active={animate && topology.resources.some((r) => r.status === "down")} />
        <TestProbe locate={locate} />
        <LabelProjector anchors={anchors} elements={elements} />
      </Canvas>
      <LabelLayer anchors={anchors} elements={elements} />
    </div>
  );
}
