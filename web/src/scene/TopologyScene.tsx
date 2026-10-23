import { Edges as Outline, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { type ReactNode, type RefObject, useEffect, useMemo, useRef, useState } from "react";
import { type PerspectiveCamera, Plane, Raycaster, Vector2, Vector3 } from "three";

import type { Relation, Resource, Topology } from "../api/client";
import { computeLayout, type Layout, type Point } from "../topology/layout";
import { StatusIcon } from "../ui/StatusIcon";
import { Glyph, NODE_Y } from "./Glyph";
import { THEMES } from "../theme/themes";
import { useThemeId } from "../theme/useTheme";
import { type Palette, paletteOf } from "./palette";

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
  onMenu?: (zone: string, at: { x: number; y: number }) => void;
}) {
  return (
    <>
      {layout.zones.map((zone) => {
        const width = zone.maxX - zone.minX;
        const depth = zone.maxZ - zone.minZ;
        const cx = (zone.minX + zone.maxX) / 2;
        const cz = (zone.minZ + zone.maxZ) / 2;
        return (
          <group key={zone.name}>
            <mesh
              position={[cx, -0.05, cz]}
              onContextMenu={(e) => {
                e.stopPropagation();
                onMenu?.(zone.name, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
              }}
            >
              <boxGeometry args={[width, 0.1, depth]} />
              <meshStandardMaterial color={palette.plate} roughness={0.9} />
              <Outline color={colors.get(zone.name) ?? palette.faint} />
            </mesh>
          </group>
        );
      })}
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
  return (
    <span className="flex max-w-[9rem] items-center gap-1 whitespace-nowrap rounded border border-line bg-bg/80 px-1.5 py-0.5 text-[10px] text-fg">
      <StatusIcon status={resource.status} className="h-2.5 w-2.5" />
      <span className="truncate">{resource.name}</span>
    </span>
  );
}

/** A DOM label pinned to a point in the scene. */
interface Anchor {
  key: string;
  x: number;
  y: number;
  z: number;
  centered: boolean;
  dimmed: boolean;
  content: ReactNode;
}

type AnchorElements = RefObject<Map<string, HTMLElement>>;

/**
 * Labels live in a plain DOM layer above the canvas (one React tree, no extra
 * roots). The projector inside the canvas moves them on every rendered frame.
 */
function LabelLayer({ anchors, elements }: { anchors: readonly Anchor[]; elements: AnchorElements }) {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
      {anchors.map((a) => (
        <div
          key={a.key}
          ref={(el) => {
            if (!el) return;
            elements.current.set(a.key, el);
            return () => {
              elements.current.delete(a.key);
            };
          }}
          className="absolute left-0 top-0"
          style={{ visibility: "hidden", opacity: a.dimmed ? 0.15 : 1 }}
        >
          {a.content}
        </div>
      ))}
    </div>
  );
}

function LabelProjector({ anchors, elements }: { anchors: readonly Anchor[]; elements: AnchorElements }) {
  const v = useMemo(() => new Vector3(), []);
  const invalidate = useThree((s) => s.invalidate);
  // New or changed labels need a frame to be positioned.
  useEffect(() => {
    invalidate();
  }, [anchors, invalidate]);
  useFrame(({ camera, size }) => {
    for (const a of anchors) {
      const el = elements.current.get(a.key);
      if (!el) continue;
      v.set(a.x, a.y, a.z).project(camera);
      const onScreen = v.z < 1 && Math.abs(v.x) <= 1.1 && Math.abs(v.y) <= 1.1;
      el.style.visibility = onScreen ? "visible" : "hidden";
      const px = ((v.x + 1) / 2) * size.width;
      const py = ((1 - v.y) / 2) * size.height;
      el.style.transform = `translate(${px.toFixed(1)}px, ${py.toFixed(1)}px)${a.centered ? " translate(-50%, -50%)" : ""}`;
    }
  });
  return null;
}

const ELEVATION = (58 * Math.PI) / 180;
const VIEW_DIRECTION = new Vector3(0, Math.sin(ELEVATION), Math.cos(ELEVATION));
const MARGIN = 0.9; // fraction of the viewport the scene may fill

/** Smallest camera distance at which every corner of the layout is on screen. */
function fitDistance(camera: PerspectiveCamera, layout: Layout, aspect: number): number {
  const hw = layout.width / 2;
  const hd = layout.depth / 2;
  const corners = [-1, 1].flatMap((sx) =>
    [-1, 1].flatMap((sz) => [0, 2].map((y) => new Vector3(sx * hw, y, sz * hd))),
  );
  const probe = camera.clone();
  probe.aspect = aspect;
  probe.updateProjectionMatrix();
  const fits = (distance: number) => {
    probe.position.copy(VIEW_DIRECTION).multiplyScalar(distance);
    probe.lookAt(0, 0, 0);
    probe.updateMatrixWorld();
    return corners.every((c) => {
      const v = c.clone().project(probe);
      return Math.abs(v.x) <= MARGIN && Math.abs(v.y) <= MARGIN && v.z < 1;
    });
  };
  let lo = 4;
  let hi = 4000;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (fits(mid)) hi = mid;
    else lo = mid;
  }
  return hi;
}

/**
 * Fits the whole layout into view on first render, when the layout size changes
 * and when the user asks for it (fitToken). Resizing alone keeps the user's camera.
 */
function CameraRig({ layout, fitToken }: { layout: Layout; fitToken: number }) {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const size = useThree((s) => s.size);
  const get = useThree((s) => s.get);
  const invalidate = useThree((s) => s.invalidate);
  const fitted = useRef("");
  const empty = layout.positions.size === 0;

  useEffect(() => {
    const { width, height } = size;
    // Background refreshes must not move the camera: refit only on first render,
    // when the first resources arrive, and on "Fit view".
    const key = `${String(empty)}:${String(fitToken)}`;
    if (width === 0 || height === 0 || fitted.current === key) return;
    fitted.current = key;
    const distance = fitDistance(camera, layout, width / height);
    camera.position.copy(VIEW_DIRECTION).multiplyScalar(distance);
    camera.lookAt(0, 0, 0);
    const controls = get().controls as {
      target: Vector3;
      maxDistance: number;
      update: () => void;
    } | null;
    if (controls) {
      // Never let the zoom limit undo the fit (narrow viewports need more distance).
      controls.maxDistance = Math.max(distance * 2.5, 60);
      controls.target.set(0, 0, 0);
      controls.update();
    }
    invalidate();
  }, [camera, get, size, layout, empty, fitToken, invalidate]);

  return null;
}

/**
 * The canvas renders on demand. Only while something is animated (a pulsing
 * "down" resource) does this keep requesting frames.
 */
function Animator({ active }: { active: boolean }) {
  useFrame(({ invalidate }) => {
    if (active) invalidate();
  });
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => {
    if (active) invalidate();
  }, [active, invalidate]);
  return null;
}

/** A connection being dragged from a resource: a line to the point under the pointer. */
interface Drag {
  fromId: string;
  start: Point2;
  moved: boolean;
}

/** Follows the pointer on the floor while a connection is dragged. */
function DragLine({ drag, layout, color }: { drag: Drag; layout: Layout; color: string }) {
  const camera = useThree((s) => s.camera);
  const canvas = useThree((s) => s.gl.domElement);
  const invalidate = useThree((s) => s.invalidate);
  const [end, setEnd] = useState<Point | null>(null);
  useEffect(() => {
    const ray = new Raycaster();
    const floor = new Plane(new Vector3(0, 1, 0), -NODE_Y);
    const hit = new Vector3();
    const onMove = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      const ndc = new Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      ray.setFromCamera(ndc, camera);
      if (ray.ray.intersectPlane(floor, hit)) {
        setEnd({ x: hit.x, z: hit.z, slot: 0 });
        invalidate();
      }
    };
    window.addEventListener("pointermove", onMove);
    return () => {
      window.removeEventListener("pointermove", onMove);
    };
  }, [camera, canvas, invalidate]);
  const start = layout.positions.get(drag.fromId);
  if (!drag.moved || !start || !end) return null;
  return <Lines segments={[[start, end]]} color={color} opacity={0.9} />;
}

/** Dev-only hook for end-to-end tests: screen coordinates of a resource. */
function TestProbe({ layout }: { layout: Layout }) {
  const camera = useThree((s) => s.camera);
  const canvas = useThree((s) => s.gl.domElement);
  useEffect(() => {
    if (!import.meta.env.DEV) return;
    const probe = {
      project(id: string): { x: number; y: number } | null {
        const p = layout.positions.get(id);
        if (!p) return null;
        camera.updateMatrixWorld();
        const v = new Vector3(p.x, NODE_Y, p.z).project(camera);
        const rect = canvas.getBoundingClientRect();
        return {
          x: rect.left + ((v.x + 1) / 2) * rect.width,
          y: rect.top + ((1 - v.y) / 2) * rect.height,
        };
      },
    };
    Object.assign(window, { __nexus3d: probe });
    return () => {
      Reflect.deleteProperty(window, "__nexus3d");
    };
  }, [layout, camera, canvas]);
  return null;
}

type Point2 = { x: number; y: number };

/** Pixels a right-button drag may move and still count as a click (it pans the view). */
const CLICK_SLOP = 5;

/**
 * Right click opens a menu, a right-button drag pans the view. Browsers send the
 * `contextmenu` event on pointer down (Linux, macOS) or up (Windows), so the menu
 * waits for the button to come up and is dropped if the pointer moved in between.
 */
function useRightClick() {
  const gesture = useRef<{ at: Point2; moved: boolean; up: boolean } | null>(null);
  const pending = useRef<(() => void) | null>(null);
  return {
    open: (show: () => void) => {
      const g = gesture.current;
      if (!g) show(); // keyboard or a long press: no right button involved
      else if (g.moved) return;
      else if (g.up) show();
      else pending.current = show;
    },
    handlers: {
      onPointerDownCapture: (e: React.PointerEvent) => {
        pending.current = null;
        gesture.current = e.button === 2 ? { at: { x: e.clientX, y: e.clientY }, moved: false, up: false } : null;
      },
      onPointerMoveCapture: (e: React.PointerEvent) => {
        const g = gesture.current;
        if (g && !g.up && Math.hypot(e.clientX - g.at.x, e.clientY - g.at.y) > CLICK_SLOP) g.moved = true;
      },
      onPointerUpCapture: (e: React.PointerEvent) => {
        const g = gesture.current;
        if (e.button !== 2 || !g) return;
        g.up = true;
        if (!g.moved) pending.current?.();
        pending.current = null;
      },
      onContextMenu: (e: React.MouseEvent) => {
        e.preventDefault(); // never the browser's menu over the scene
      },
    },
  };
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
  const layout = useMemo(
    () => computeLayout(topology.resources, declaredZones),
    [topology.resources, declaredZones],
  );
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

  const anchors = useMemo(() => {
    const result: Anchor[] = layout.zones.map((zone) => ({
      key: `zone:${zone.name}`,
      x: zone.minX + 0.2,
      y: 0.02,
      z: zone.maxZ - 0.2,
      centered: false,
      dimmed: false,
      content: (
        <span className="mono-label flex items-center gap-1.5 pt-1 text-faint">
          {zoneColors.get(zone.name) ? (
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: zoneColors.get(zone.name) }} />
          ) : null}
          {zone.name}
        </span>
      ),
    }));
    const labelled = showAllLabels ? topology.resources : focus ? [focus] : [];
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
  }, [layout, topology.resources, showAllLabels, focus, shownIds, zoneColors]);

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
        {drag ? <DragLine key={drag.fromId} drag={drag} layout={layout} color={palette.ember} /> : null}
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
        <CameraRig layout={layout} fitToken={fitToken} />
        <Animator active={animate && topology.resources.some((r) => r.status === "down")} />
        <TestProbe layout={layout} />
        <LabelProjector anchors={anchors} elements={elements} />
      </Canvas>
      <LabelLayer anchors={anchors} elements={elements} />
    </div>
  );
}
