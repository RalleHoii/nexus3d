import { OrbitControls } from "@react-three/drei";
import { Canvas, type ThreeEvent, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Color, Fog, Vector3 } from "three";

import type { Load, Resource, Topology } from "../api/client";
import { useLoad, useSources } from "../api/queries";
import { type Anchor, Animator, CameraRig,
  FocusRig, DragLine, LabelLayer, LabelProjector, TestProbe } from "../scene/common";
import { CLICK_SLOP, type Drag, type Point2, useRightClick } from "../scene/gestures";
import { THEMES } from "../theme/themes";
import { useThemeId } from "../theme/useTheme";
import { recall, remember } from "../ui/remember";
import { StatusIcon } from "../ui/StatusIcon";
import { type ArcColors, Arcs } from "./Arcs";
import { classifyArcs, moving } from "./arcs";
import { FrameJudge } from "./frames";
import { Building } from "./Building";
import { lazyChunk } from "../ui/chunks";
import { BlockPlate, DistrictBlock, PLATE, StreetLamps, Streets } from "./Ground";
import { BASE, topOf } from "./looks";
import { cityLayout } from "./layout";
import { cpuShare } from "./load";
import { useNames } from "../topology/names";

const Effects = lazyChunk(() => import("./Effects"));

const NO_COLORS: ReadonlyMap<string, string> = new Map();
const NO_ZONES: readonly string[] = [];
const NETWORKS_KEY = "city-networks";
/** Healthy buildings other than hosts are named only nearby (and when hovered). */
const NEAR = 30;
/** How long the buildings take to rise on the first view, all together. */
const INTRO_SECONDS = 2.2;

/** Tells once when consecutive frames are slow (pauses of on-demand rendering ignored). */
function SlowFrames({ onSlow }: { onSlow: () => void }) {
  const judge = useMemo(() => new FrameJudge(), []);
  useFrame((_, delta) => {
    if (judge.add(delta)) onSlow();
  });
  return null;
}

/**
 * Shadows are drawn again only when something that casts them changed (layout, status,
 * filter, theme), or every frame while the buildings rise: an orbit alone redraws no
 * shadow map.
 */
function ShadowUpdates({ live, version }: { live: boolean; version: readonly unknown[] }) {
  const get = useThree((s) => s.get);
  useEffect(() => {
    const { gl, invalidate } = get();
    gl.shadowMap.autoUpdate = live;
    gl.shadowMap.needsUpdate = true;
    invalidate();
  }, [get, live, version]);
  return null;
}

export type EffectsChoice = "auto" | "full" | "light";
const CHOICES: readonly EffectsChoice[] = ["auto", "full", "light"];

/** Shadows and glow, or plain: per browser; "auto" drops to plain if frames get slow. */
function useEffectsChoice(): [EffectsChoice, (choice: EffectsChoice) => void] {
  const [choice, setChoice] = useState<EffectsChoice>(() => {
    const saved = recall("city-effects");
    return CHOICES.find((c) => c === saved) ?? "auto";
  });
  return [
    choice,
    (next) => {
      setChoice(next);
      remember("city-effects", next);
    },
  ];
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function LabelChip({ resource }: { resource: Resource }) {
  const names = useNames();
  return (
    <span className="flex max-w-[9rem] items-center gap-1 whitespace-nowrap rounded border border-line bg-bg/85 px-1.5 py-0.5 text-[10px] text-fg">
      <StatusIcon status={resource.status} className="h-2.5 w-2.5" />
      <span className="truncate">{names.shown(resource)}</span>
    </span>
  );
}

/** What the city's shapes and lights mean: honest about what is not shown. */
function Legend({
  light,
  effects,
  onEffects,
  slow,
  loads,
  networks,
  onNetworks,
}: {
  light: boolean;
  effects: EffectsChoice;
  onEffects: (choice: EffectsChoice) => void;
  slow: boolean;
  /** Whether any building shows load. */
  loads: boolean;
  /** How many networks there are, and whether they are drawn. */
  networks: { count: number; shown: boolean };
  onNetworks: (shown: boolean) => void;
}) {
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
          <p>
            Arcs: dependencies, with an arrowhead at what is needed (red where it is down); lights run along those of the selection
            and of failures. On the ground: runs on, member of.
          </p>
          <p className="mt-2 text-faint">
            Height shows the type, and grows with how much depends on it.{" "}
            {loads
              ? "The column of light on the front: the share of its host's CPU in use (another colour from 85 %), where an agent or the demo measures it; the details list CPU and memory."
              : "No source reports load yet; with an agent, a column of light shows the CPU in use."}
          </p>
          {networks.count > 0 ? (
            <label className="mt-3 flex items-center gap-2 text-fg">
              <input
                type="checkbox"
                checked={networks.shown}
                onChange={(e) => {
                  onNetworks(e.target.checked);
                }}
                className="accent-[var(--ember)]"
              />
              Show networks ({networks.count})
              <span className="text-faint">: Docker creates one per project; the list shows them</span>
            </label>
          ) : null}
          <fieldset className="mt-3">
            <legend className="mb-1 text-fg">Effects</legend>
            <div className="flex gap-1">
              {CHOICES.map((c) => (
                <button
                  key={c}
                  type="button"
                  aria-pressed={effects === c}
                  onClick={() => {
                    onEffects(c);
                  }}
                  className="mono-label rounded border border-line px-2 py-1 text-muted aria-pressed:border-ember aria-pressed:text-fg"
                >
                  {c === "auto" ? "Auto" : c === "full" ? "Shadows and glow" : "Plain"}
                </button>
              ))}
            </div>
            <p role="status" className="mt-1 text-faint">
              {effects === "auto" && slow ? "Plain in this session: frames were slow here." : ""}
            </p>
          </fieldset>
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
function shareOf(load: Load | undefined): number | null {
  return load ? cpuShare(load) : null;
}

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
  const loadItems = useLoad().data;
  const load = useMemo(() => new Map((loadItems ?? []).map((l) => [l.resource_id, l])), [loadItems]);
  const loadColors = useMemo(() => ({ normal: theme.scene.load[0], hot: theme.scene.load[1] }), [theme]);
  const animate = useMemo(() => !prefersReducedMotion(), []);
  const shownIds = focusIds ?? visibleIds;
  // Networks (Docker makes one per Compose project) are left out unless asked for: as
  // buildings they crowded the city and added a line from every container.
  const [networks, setNetworks] = useState(() => recall(NETWORKS_KEY) === "on");
  const sources = useSources().data;
  const sourceNames = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s.name])), [sources]);
  const sourceKinds = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s.kind])), [sources]);
  const drawn = useMemo(
    () => (networks ? topology.resources : topology.resources.filter((r) => r.type !== "network")),
    [topology.resources, networks],
  );
  const city = useMemo(
    () => cityLayout(drawn, declaredZones, topology.relations, sourceNames, sourceKinds),
    [drawn, declaredZones, topology.relations, sourceNames, sourceKinds],
  );
  const [effects, setEffects] = useEffectsChoice();
  const [slow, setSlow] = useState(false);
  const full = effects === "full" || (effects === "auto" && !slow);
  // The buildings rise once, on the first view; later arrivals rise at once.
  const [intro, setIntro] = useState(animate);
  useEffect(() => {
    if (!intro) return;
    const done = setTimeout(() => {
      setIntro(false);
    }, INTRO_SECONDS * 1000);
    return () => {
      clearTimeout(done);
    };
  }, [intro]);
  const byId = useMemo(() => new Map(topology.resources.map((r) => [r.id, r])), [topology.resources]);
  const bounds = useMemo(
    () => ({ width: city.width, depth: city.depth, height: 6, empty: city.lots.size === 0, elevation: 30 }),
    [city],
  );
  const locate = useCallback(
    (id: string) => {
      const lot = city.lots.get(id);
      return lot ? new Vector3(lot.x, BASE + lot.shape.h / 2, lot.z) : null;
    },
    [city],
  );
  const selectedAt = useMemo(() => (selectedId ? locate(selectedId) : null), [selectedId, locate]);
  /** Points on a building, from its middle up: the probe takes the first one in sight. */
  const candidates = useCallback(
    (id: string) => {
      const lot = city.lots.get(id);
      if (!lot) return [];
      const { w, d, h } = lot.shape;
      const out: Vector3[] = [];
      for (const y of [0.5, 0.75, 0.95, 0.25]) {
        for (const [dx, dz] of [[0, 0], [0, 0.4], [-0.3, 0.4], [0.3, 0.4]] as const) {
          out.push(new Vector3(lot.x + dx * w, BASE + y * h, lot.z + dz * d));
        }
      }
      return out;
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

  const elements = useRef(new Map<string, HTMLElement>());
  const anchors = useMemo(() => {
    const result: Anchor[] = city.districts.map((d) => ({
      key: `zone:${d.key}`,
      x: d.minX + 0.3,
      y: BASE,
      z: d.maxZ - 0.3,
      centered: false,
      dimmed: false,
      priority: 60,
      content: (
        <span className="mono-label flex items-center gap-1.5 pt-1 text-muted">
          {d.zone && zoneColors.get(d.zone) ? (
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: zoneColors.get(d.zone) }} />
          ) : null}
          {d.name}
          {d.zone === null ? <span className="normal-case text-faint">· no zone</span> : null}
        </span>
      ),
    }));
    // A guest's name on its block, always readable (it says what the buildings run on):
    // where labels would cover each other it stays, only the selection's goes first.
    for (const b of city.blocks) {
      result.push({
        key: `block:${b.key}`,
        x: b.minX + 0.2,
        y: BASE + PLATE,
        z: b.maxZ - 0.15,
        centered: false,
        dimmed: false,
        priority: 85,
        // Where its corner is taken by a neighbour's label, another corner of the block.
        alternatives: [
          { x: b.maxX - 2.2, y: BASE + PLATE, z: b.maxZ - 0.15 },
          { x: b.minX + 0.2, y: BASE + PLATE, z: b.minZ + 0.6 },
          { x: b.maxX - 2.2, y: BASE + PLATE, z: b.minZ + 0.6 },
        ],
        content: (
          <span className="mono-label mt-0.5 inline-block rounded-sm bg-raised/85 px-1 normal-case text-fg">{b.name}</span>
        ),
      });
    }
    for (const r of topology.resources) {
      const lot = city.lots.get(r.id);
      if (!lot) continue;
      // Hosts, failures and the selection are named from afar, the rest nearby ("unknown"
      // is no failure: a network or a device without a check). Where labels would
      // cover each other, the more important one stays. The hovered one is shown by
      // the projector (`always`), so hovering redraws no label.
      const failing = r.status === "down" || r.status === "degraded";
      const always = r.type === "host" || failing || r.id === selectedId;
      result.push({
        key: `resource:${r.id}`,
        x: lot.x,
        y: BASE + topOf(r.type, lot.shape.w, lot.shape.d, lot.shape.h) + 0.45 + (lot.slot % 2) * 0.45,
        z: lot.z,
        centered: true,
        dimmed: !shownIds.has(r.id),
        near: always ? undefined : NEAR,
        priority:
          r.id === selectedId ? 90 : r.status === "down" ? 80 : r.status === "degraded" ? 70 : r.type === "host" ? 50 : 10,
        content: <LabelChip resource={r} />,
      });
    }
    return result;
  }, [city, topology.resources, selectedId, shownIds, zoneColors]);

  const scene = theme.scene;
  const span = Math.max(city.width, city.depth, 20);
  const fog = useMemo(
    () => (scene.fog > 0 ? new Fog(new Color(scene.sky[1]), span * 1.1, span * (1.1 + scene.fog)) : null),
    [scene.fog, scene.sky, span],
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
  const active = animate && (intro || moving(arcs, topology.resources, shownIds));
  // A new value whenever something that casts shadows may have changed.
  const shadowVersion = useMemo(
    () => [city, topology.resources, shownIds, themeId, full],
    [city, topology.resources, shownIds, themeId, full],
  );
  const zoneMenuAt = (zone: string | null) => (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    zoneMenu?.(zone, { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY });
  };
  // A drag (an orbit, a connection) that ends on the ground or a district is not a click.
  const deselect = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    if (e.delta <= CLICK_SLOP) onSelect(null);
  };

  return (
    <div className="relative h-full w-full" {...rightClick.handlers}>
      <Canvas
        frameloop={frameloop}
        camera={{ position: [0, 24, 20], fov: 38, near: 0.1, far: 5000 }}
        shadows={full ? "percentage" : false}
        dpr={[1, 2]}
        onPointerMissed={(event) => {
          if (event.type === "contextmenu") zoneMenu?.(null, { x: event.clientX, y: event.clientY });
          else onSelect(null);
        }}
        // The horizon is fogged into the sky's lower colour: the sky meets it there.
        style={{ background: `linear-gradient(to bottom, ${scene.sky[0]} 0%, ${scene.sky[1]} 38%, ${scene.sky[1]} 100%)` }}
        aria-label="3D city"
        // Light themes without tone mapping: paper stays white. Set when the canvas is made.
        flat={theme.light}
        key={theme.light ? "light" : "dark"}
      >
        {fog ? <primitive attach="fog" object={fog} /> : null}
        <ambientLight intensity={scene.ambient} />
        <hemisphereLight args={[theme.light ? "#ffffff" : "#8899ff", scene.street, 0.45]} />
        <directionalLight
          position={[span * 0.45, span * 0.8, span * 0.35]}
          intensity={scene.sun}
          castShadow={full}
          shadow-mapSize={[2048, 2048]}
          shadow-camera-left={-span * 0.9}
          shadow-camera-right={span * 0.9}
          shadow-camera-top={span * 0.9}
          shadow-camera-bottom={-span * 0.9}
          shadow-camera-far={span * 3}
          shadow-bias={-0.0005}
          shadow-radius={3}
          shadow-intensity={scene.shadow}
        />
        {/* Empty streets: nothing selected (they catch clicks, so no "missed" event). */}
        <Streets scene={scene} span={span} shadows={full} onClick={deselect} onMenu={zoneMenuAt(null)} />
        {city.districts.map((d) => (
          <DistrictBlock
            key={d.key}
            district={d}
            scene={scene}
            outline={(d.zone && zoneColors.get(d.zone)) || scene.edge}
            shadows={full}
            onClick={deselect}
            onMenu={zoneMenuAt(d.zone)}
          />
        ))}
        {city.blocks.map((b) => {
          const zone = city.districts.find((d) => d.key === b.district)?.zone;
          return (
            <BlockPlate
              key={b.key}
              block={b}
              scene={scene}
              outline={(zone && zoneColors.get(zone)) || scene.edge}
              shadows={full}
              onClick={deselect}
              onMenu={zoneMenuAt(zone ?? null)}
            />
          );
        })}
        <StreetLamps districts={city.districts} scene={scene} glow={!theme.light} />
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
              shadows={full}
              load={shareOf(load.get(r.id))}
              loadColors={loadColors}
              rise={animate ? (intro ? ((lot.x + lot.z) / (city.width + city.depth + 1) + 0.5) * (INTRO_SECONDS - 0.9) : 0) : null}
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
        <FocusRig id={selectedAt ? selectedId : null} target={selectedAt} animate={animate} />
        {/* Frames only while something moves: the ring around a failure that is not
            dimmed, lights on the arcs of the selection, the focus or a failure. */}
        <Animator active={active} />
        <TestProbe locate={locate} candidates={candidates} />
        <LabelProjector anchors={anchors} elements={elements} always={hoveredId ? `resource:${hoveredId}` : null} />
        {effects === "auto" && !slow ? (
          <SlowFrames
            onSlow={() => {
              setSlow(true);
            }}
          />
        ) : null}
        {full ? <ShadowUpdates live={intro} version={shadowVersion} /> : null}
        {/* Glow only in the night themes; light themes get their shadows without a second pass. */}
        {full && scene.bloom > 0 ? (
          <Suspense fallback={null}>
            <Effects bloom={scene.bloom} />
          </Suspense>
        ) : null}
      </Canvas>
      <LabelLayer anchors={anchors} elements={elements} />
      <Legend
        light={theme.light}
        effects={effects}
        onEffects={setEffects}
        slow={slow}
        loads={topology.resources.some((r) => shownIds.has(r.id) && shareOf(load.get(r.id)) !== null)}
        networks={{ count: topology.resources.filter((r) => r.type === "network").length, shown: networks }}
        onNetworks={(shown) => {
          setNetworks(shown);
          remember(NETWORKS_KEY, shown ? "on" : null);
        }}
      />
    </div>
  );
}
