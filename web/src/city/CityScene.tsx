import { Edges as Outline, OrbitControls } from "@react-three/drei";
import { Canvas, type ThreeEvent } from "@react-three/fiber";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Color, Fog, Vector3 } from "three";

import type { Resource, Topology } from "../api/client";
import { type Anchor, Animator, CameraRig, DragLine, LabelLayer, LabelProjector, TestProbe } from "../scene/common";
import { CLICK_SLOP, type Drag, type Point2, useRightClick } from "../scene/gestures";
import { THEMES } from "../theme/themes";
import { useThemeId } from "../theme/useTheme";
import { StatusIcon } from "../ui/StatusIcon";
import { type ArcColors, Arcs } from "./Arcs";
import { classifyArcs, moving } from "./arcs";
import { Building } from "./Building";
import { BASE } from "./looks";
import { cityLayout } from "./layout";

const NO_COLORS: ReadonlyMap<string, string> = new Map();
const NO_ZONES: readonly string[] = [];
/** Every label for small cities; above that, labels of the rest only nearby. */
const ALL_LABELS_UP_TO = 40;
const NEAR = 26;

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function LabelChip({ resource }: { resource: Resource }) {
  return (
    <span className="flex max-w-[9rem] items-center gap-1 whitespace-nowrap rounded border border-line bg-bg/85 px-1.5 py-0.5 text-[10px] text-fg">
      <StatusIcon status={resource.status} className="h-2.5 w-2.5" />
      <span className="truncate">{resource.name}</span>
    </span>
  );
}

/** What the city's shapes and lights mean: honest about what is not shown. */
function Legend({ light }: { light: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="absolute bottom-4 left-4 max-w-xs">
      {open ? (
        <div id="city-legend" className="mb-2 rounded-lg border border-line bg-raised/95 p-3 text-xs text-muted">
          <p className="mb-1 text-fg">Buildings by type</p>
          <p>
            Lighthouse website · mast DNS · pavilion certificate · gate proxy · tower service or container · block VM
            · silo database · hall with antenna host · yard network · cabinet device.
          </p>
          <p className="mb-1 mt-2 text-fg">Status</p>
          <p>
            {light
              ? "Plain: healthy · hatched: degraded · dark with a ring: down · pale: unknown."
              : "Lit: healthy · amber, hatched: degraded · dark with a ring: down · pale: unknown."}
          </p>
          <p className="mb-1 mt-2 text-fg">Lines</p>
          <p>Arcs: dependencies, lights flow towards what is needed (red where it is down). On the ground: runs on, member of.</p>
          <p className="mt-2 text-faint">Height shows the type, not load: no source reports load yet.</p>
        </div>
      ) : null}
      <button
        type="button"
        aria-expanded={open}
        aria-controls="city-legend"
        onClick={() => {
          setOpen(!open);
        }}
        className="mono-label rounded-md border border-line bg-raised px-3 py-1.5 text-muted hover:border-line-strong hover:text-fg"
      >
        Legend
      </button>
    </div>
  );
}

/**
 * The city (ADR 0018): one district per zone, a building per resource, its shape by
 * type and its light by status; arcs for dependencies. Same interactions as the
 * topology: select, menus, connect by dragging, focus.
 */
export default function CityScene({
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
  onZoneMenu?: (zone: string | null, at: Point2) => void;
  fitToken?: number;
  focusIds?: ReadonlySet<string> | null;
  frameloop?: "demand" | "always";
  canConnectFrom?: (id: string) => boolean;
  onConnectDrag?: (fromId: string, toId: string) => void;
  zoneColors?: ReadonlyMap<string, string>;
  declaredZones?: readonly string[];
}) {
  const themeId = useThemeId();
  const theme = THEMES[themeId];
  const animate = useMemo(() => !prefersReducedMotion(), []);
  const shownIds = focusIds ?? visibleIds;
  const city = useMemo(() => cityLayout(topology.resources, declaredZones), [topology.resources, declaredZones]);
  const byId = useMemo(() => new Map(topology.resources.map((r) => [r.id, r])), [topology.resources]);
  const bounds = useMemo(
    () => ({ width: city.width, depth: city.depth, height: 4, empty: city.lots.size === 0, elevation: 40 }),
    [city],
  );
  const locate = useCallback(
    (id: string) => {
      const lot = city.lots.get(id);
      return lot ? new Vector3(lot.x, BASE + lot.shape.h / 2, lot.z) : null;
    },
    [city],
  );
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const rightClick = useRightClick();
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const controlsRef = useRef<{ enabled: boolean } | null>(null);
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
  const select = useCallback(
    (id: string) => {
      if (!dragRef.current?.moved) onSelect(id);
    },
    [onSelect],
  );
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

  const many = topology.resources.length > ALL_LABELS_UP_TO;
  const elements = useRef(new Map<string, HTMLElement>());
  const anchors = useMemo(() => {
    const result: Anchor[] = city.districts.map((d) => ({
      key: `zone:${d.name}`,
      x: d.minX + 0.3,
      y: BASE,
      z: d.maxZ - 0.3,
      centered: false,
      dimmed: false,
      content: (
        <span className="mono-label flex items-center gap-1.5 pt-1 text-muted">
          {zoneColors.get(d.name) ? (
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: zoneColors.get(d.name) }} />
          ) : null}
          {d.name}
        </span>
      ),
    }));
    for (const r of topology.resources) {
      const lot = city.lots.get(r.id);
      if (!lot) continue;
      // In a large city only hosts and what needs attention are named from afar.
      // The hovered one is shown by the projector (`always`), so hovering redraws no label.
      const always = !many || r.type === "host" || r.status !== "healthy" || r.id === selectedId;
      result.push({
        key: `resource:${r.id}`,
        x: lot.x,
        y: BASE + lot.shape.h + 0.55 + (lot.slot % 2) * 0.45,
        z: lot.z,
        centered: true,
        dimmed: !shownIds.has(r.id),
        near: always ? undefined : NEAR,
        content: <LabelChip resource={r} />,
      });
    }
    return result;
  }, [city, topology.resources, many, selectedId, shownIds, zoneColors]);

  const scene = theme.scene;
  const span = Math.max(city.width, city.depth, 20);
  const fog = useMemo(
    () => (scene.fog > 0 ? new Fog(new Color(scene.ground), span * 0.9, span * (0.9 + scene.fog)) : null),
    [scene.fog, scene.ground, span],
  );
  const arcs = useMemo(
    () => classifyArcs(topology.relations, city, byId, visibleIds, selectedId, focusIds),
    [topology.relations, city, byId, visibleIds, selectedId, focusIds],
  );
  const colors = useMemo<ArcColors>(
    () => ({
      normal: theme.tokens.steel,
      dim: theme.tokens.faint,
      highlight: theme.tokens.ember,
      broken: scene.monochrome ? "#000000" : theme.tokens.status.down,
      ground: scene.edge,
    }),
    [theme, scene],
  );
  const active = animate && moving(arcs, topology.resources, shownIds);
  // A drag (an orbit, a connection) that ends on the ground or a district is not a click.
  const deselect = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    if (e.delta <= CLICK_SLOP) onSelect(null);
  };

  return (
    <div className="relative h-full w-full" {...rightClick.handlers}>
      <Canvas
        frameloop={frameloop}
        camera={{ position: [0, 24, 20], fov: 35, near: 0.1, far: 5000 }}
        dpr={[1, 2]}
        onPointerMissed={(event) => {
          if (event.type === "contextmenu") zoneMenu?.(null, { x: event.clientX, y: event.clientY });
          else onSelect(null);
        }}
        style={{ background: scene.ground }}
        aria-label="3D city"
        // Light themes without tone mapping: paper stays white. Set when the canvas is made.
        flat={theme.light}
        key={theme.light ? "light" : "dark"}
      >
        {fog ? <primitive attach="fog" object={fog} /> : null}
        <ambientLight intensity={scene.ambient} />
        <hemisphereLight args={[theme.light ? "#ffffff" : "#8899ff", scene.ground, 0.35]} />
        <directionalLight position={[14, 22, 12]} intensity={scene.sun} />
        {/* Empty ground: nothing selected (it catches clicks, so no "missed" event). */}
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.02, 0]} onClick={deselect} onContextMenu={(e) => {
          e.stopPropagation();
          zoneMenu?.(null, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
        }}>
          <planeGeometry args={[span * 4, span * 4]} />
          {/* Unlit: the ground in its own colour, paper stays paper. */}
          <meshBasicMaterial color={scene.ground} />
        </mesh>
        {scene.glass ? <gridHelper args={[span * 2, Math.round(span), scene.edge, scene.district]} position={[0, -0.01, 0]} /> : null}
        {city.districts.map((d) => (
          <mesh
            key={d.name}
            position={[(d.minX + d.maxX) / 2, 0, (d.minZ + d.maxZ) / 2]}
            onClick={deselect}
            onContextMenu={(e) => {
              e.stopPropagation();
              zoneMenu?.(d.name, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
            }}
          >
            <boxGeometry args={[d.maxX - d.minX, BASE * 2, d.maxZ - d.minZ]} />
            <meshStandardMaterial color={scene.district} roughness={0.95} transparent={scene.glass} opacity={scene.glass ? 0.6 : 1} />
            <Outline color={zoneColors.get(d.name) ?? scene.edge} />
          </mesh>
        ))}
        <Arcs groups={arcs} colors={colors} animate={animate} />
        {drag ? (
          <DragLine key={drag.fromId} start={locate(drag.fromId)} floor={BASE + 1} moved={drag.moved} color={theme.tokens.ember} />
        ) : null}
        {topology.resources.map((r) => {
          const lot = city.lots.get(r.id);
          if (!lot) return null;
          return (
            <Building
              key={r.id}
              id={r.id}
              type={r.type}
              status={r.status}
              lot={lot}
              theme={themeId}
              dimmed={!shownIds.has(r.id)}
              selected={r.id === selectedId}
              hovered={r.id === hoveredId}
              ember={theme.tokens.ember}
              animate={animate}
              onSelect={select}
              onHover={setHoveredId}
              onMenu={resourceMenu}
              onPress={press}
              onRelease={release}
            />
          );
        })}
        <OrbitControls ref={controlsRef as never} makeDefault enableDamping maxPolarAngle={Math.PI / 2.25} minDistance={6} />
        <CameraRig bounds={bounds} fitToken={fitToken} />
        {/* Frames only while something moves: the ring around a failure that is not
            dimmed, lights on the arcs of the selection, the focus or a failure. */}
        <Animator active={active} />
        <TestProbe locate={locate} />
        <LabelProjector anchors={anchors} elements={elements} always={hoveredId ? `resource:${hoveredId}` : null} />
      </Canvas>
      <LabelLayer anchors={anchors} elements={elements} />
      <Legend light={theme.light} />
    </div>
  );
}
