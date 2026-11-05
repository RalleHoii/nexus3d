import { type Box, firstFree } from "./placement";
/**
 * What the 3D views share: labels pinned to the scene, the camera that fits the
 * whole picture, rendering on demand, right click versus right drag, dragging a
 * connection, and the probe the end-to-end tests use.
 */
import { useFrame, useThree } from "@react-three/fiber";
import { type ReactNode, type RefObject, useEffect, useMemo, useRef, useState } from "react";
import {
  type Material,
  type Mesh,
  type Object3D,
  type PerspectiveCamera,
  Plane,
  Raycaster,
  type Texture,
  Vector2,
  Vector3,
} from "three";

import { inView } from "./inView";

/** A DOM label pinned to a point in the scene. */
export interface Anchor {
  key: string;
  x: number;
  y: number;
  z: number;
  centered: boolean;
  dimmed: boolean;
  content: ReactNode;
  /** Shown only while the camera is closer than this (city labels nearby). */
  near?: number;
  /** With priorities, a label that would cover one of higher priority is hidden
   * (decluttering); without, every label on screen is shown. */
  priority?: number;
  /** Other places for the label, tried in turn when its own is taken (a block's
   * other corners): it moves instead of being hidden. */
  alternatives?: readonly { x: number; y: number; z: number }[];
}


export type AnchorElements = RefObject<Map<string, HTMLElement>>;

/**
 * Labels live in a plain DOM layer above the canvas (one React tree, no extra
 * roots). The projector inside the canvas moves them on every rendered frame.
 */
export function LabelLayer({ anchors, elements }: { anchors: readonly Anchor[]; elements: AnchorElements }) {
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

/** Moves the labels; `always` names one shown however far away (the hovered one). */
export function LabelProjector({
  anchors,
  elements,
  always = null,
}: {
  anchors: readonly Anchor[];
  elements: AnchorElements;
  always?: string | null;
}) {
  const v = useMemo(() => new Vector3(), []);
  const invalidate = useThree((s) => s.invalidate);
  // New or changed labels need a frame to be positioned.
  useEffect(() => {
    invalidate();
  }, [anchors, always, invalidate]);
  // Highest priority first; the hovered label goes before all.
  const ordered = useMemo(
    () =>
      anchors.some((a) => a.priority !== undefined)
        ? [...anchors].sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0))
        : null,
    [anchors],
  );
  // Label sizes, measured once per label (reading them every frame forces layout).
  const sizes = useRef(new Map<string, [number, number]>());
  useEffect(() => {
    sizes.current.clear();
  }, [anchors]);
  useFrame(({ camera, size }) => {
    const placed: Box[] = [];
    const list = ordered ? [...(always ? anchors.filter((a) => a.key === always) : []), ...ordered] : anchors;
    const done = new Set<string>();
    for (const a of list) {
      if (done.has(a.key)) continue;
      done.add(a.key);
      const el = elements.current.get(a.key);
      if (!el) continue;
      v.set(a.x, a.y, a.z);
      const close = a.near === undefined || a.key === always || camera.position.distanceTo(v) < a.near;
      v.project(camera);
      let onScreen = close && v.z < 1 && Math.abs(v.x) <= 1.1 && Math.abs(v.y) <= 1.1;
      let px = ((v.x + 1) / 2) * size.width;
      let py = ((1 - v.y) / 2) * size.height;
      if (onScreen && ordered) {
        let wh = sizes.current.get(a.key);
        if (!wh) {
          wh = [el.offsetWidth, el.offsetHeight];
          sizes.current.set(a.key, wh);
        }
        const [w, h] = wh;
        const boxAt = (x: number, y: number): Box => {
          const left = a.centered ? x - w / 2 : x;
          const top = a.centered ? y - h / 2 : y;
          return [left - 2, top - 1, left + w + 2, top + h + 1];
        };
        // Its own place first, then the alternatives (projected the same way).
        const spots: [number, number][] = [[px, py]];
        for (const alt of a.alternatives ?? []) {
          v.set(alt.x, alt.y, alt.z).project(camera);
          if (v.z < 1) spots.push([((v.x + 1) / 2) * size.width, ((1 - v.y) / 2) * size.height]);
        }
        const free = firstFree(spots.map(([x, y]) => boxAt(x, y)), placed);
        const spot = spots[free];
        if (free < 0 || !spot) onScreen = false;
        else {
          [px, py] = spot;
          placed.push(boxAt(px, py));
        }
      }
      el.style.visibility = onScreen ? "visible" : "hidden";
      el.style.transform = `translate(${px.toFixed(1)}px, ${py.toFixed(1)}px)${a.centered ? " translate(-50%, -50%)" : ""}`;
    }
  });
  return null;
}

/** The view direction from above, at `degrees` over the ground. */
function viewFrom(degrees: number): Vector3 {
  const a = (degrees * Math.PI) / 180;
  return new Vector3(0, Math.sin(a), Math.cos(a));
}
const MARGIN = 0.9; // fraction of the viewport the scene may fill

/** Smallest camera distance at which every corner of the layout is on screen. */
function fitDistance(camera: PerspectiveCamera, bounds: Bounds, aspect: number): number {
  const hw = bounds.width / 2;
  const hd = bounds.depth / 2;
  const corners = [-1, 1].flatMap((sx) =>
    [-1, 1].flatMap((sz) => [0, bounds.height].map((y) => new Vector3(sx * hw, y, sz * hd))),
  );
  const probe = camera.clone();
  probe.aspect = aspect;
  probe.updateProjectionMatrix();
  const fits = (distance: number) => {
    probe.position.copy(viewFrom(bounds.elevation ?? 58)).multiplyScalar(distance);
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
export interface Bounds {
  width: number;
  depth: number;
  /** The tallest thing to keep in view. */
  height: number;
  empty: boolean;
  /** Degrees over the ground the camera looks from (default 58, the topology's). */
  elevation?: number;
}

export function CameraRig({ bounds, fitToken }: { bounds: Bounds; fitToken: number }) {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const size = useThree((s) => s.size);
  const get = useThree((s) => s.get);
  const invalidate = useThree((s) => s.invalidate);
  const fitted = useRef("");
  const empty = bounds.empty;

  useEffect(() => {
    const { width, height } = size;
    // Background refreshes must not move the camera: refit only on first render,
    // when the first resources arrive, and on "Fit view".
    const key = `${String(empty)}:${String(fitToken)}`;
    if (width === 0 || height === 0 || fitted.current === key) return;
    fitted.current = key;
    const distance = fitDistance(camera, bounds, width / height);
    camera.position.copy(viewFrom(bounds.elevation ?? 58)).multiplyScalar(distance);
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
  }, [camera, get, size, bounds, empty, fitToken, invalidate]);

  return null;
}

/**
 * Brings the selection into view (product review): a resource chosen in the list, the
 * palette or a link that is outside the picture is panned to, keeping the zoom and the
 * angle. One already in view (e.g. just clicked in 3D) leaves the camera alone.
 */
export function FocusRig({ id, target, animate }: { id: string | null; target: Vector3 | null; animate: boolean }) {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const get = useThree((s) => s.get);
  const invalidate = useThree((s) => s.invalidate);
  const glide = useRef<{ from: Vector3; to: Vector3; t: number } | null>(null);
  // Only a newly chosen resource moves the camera: a layout that shifts in the
  // background must not pull it back to a selection the user panned away from.
  const latest = useRef(target);
  useEffect(() => {
    latest.current = target; // runs before the effect below, which reads it
  });

  useEffect(() => {
    glide.current = null;
    const target = latest.current;
    if (!id || !target) return;
    const controls = get().controls as { target: Vector3; update: () => void } | null;
    if (!controls || inView(camera, target)) return;
    const to = new Vector3(target.x, controls.target.y, target.z);
    if (!animate) {
      camera.position.add(to.clone().sub(controls.target));
      controls.target.copy(to);
      controls.update();
      invalidate();
      return;
    }
    glide.current = { from: controls.target.clone(), to, t: 0 };
    invalidate();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only a new selection moves the camera
  }, [id]);

  useFrame((_, delta) => {
    const g = glide.current;
    const controls = get().controls as { target: Vector3; update: () => void } | null;
    if (!g || !controls) return;
    g.t = Math.min(1, g.t + delta / 0.45);
    const eased = 1 - (1 - g.t) ** 3;
    const next = g.from.clone().lerp(g.to, eased);
    camera.position.add(next.clone().sub(controls.target));
    controls.target.copy(next);
    controls.update();
    if (g.t >= 1) glide.current = null;
    invalidate();
  });
  return null;
}

/**
 * The canvas renders on demand. Only while something is animated (a pulsing
 * "down" resource) does this keep requesting frames.
 */
export function Animator({ active }: { active: boolean }) {
  useFrame(({ invalidate }) => {
    if (active) invalidate();
  });
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => {
    if (active) invalidate();
  }, [active, invalidate]);
  return null;
}


/** Follows the pointer on the floor while a connection is dragged. */
export function DragLine({ start, floor, color, moved }: {
  start: Vector3 | null;
  /** Height of the plane the pointer is followed on. */
  floor: number;
  color: string;
  moved: boolean;
}) {
  const camera = useThree((s) => s.camera);
  const canvas = useThree((s) => s.gl.domElement);
  const invalidate = useThree((s) => s.invalidate);
  const [end, setEnd] = useState<Vector3 | null>(null);
  useEffect(() => {
    const ray = new Raycaster();
    const plane = new Plane(new Vector3(0, 1, 0), -floor);
    const hit = new Vector3();
    const onMove = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      const ndc = new Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      ray.setFromCamera(ndc, camera);
      if (ray.ray.intersectPlane(plane, hit)) {
        setEnd(hit.clone());
        invalidate();
      }
    };
    window.addEventListener("pointermove", onMove);
    return () => {
      window.removeEventListener("pointermove", onMove);
    };
  }, [camera, canvas, invalidate, floor]);
  const positions = useMemo(
    () => (start && end ? new Float32Array([start.x, start.y, start.z, end.x, end.y, end.z]) : null),
    [start, end],
  );
  if (!moved || !positions) return null;
  return (
    <lineSegments frustumCulled={false}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <lineBasicMaterial color={color} transparent opacity={0.9} />
    </lineSegments>
  );
}

/** Dev-only hook for end-to-end tests: screen coordinates of a resource. */
/**
 * Dev-only hook for end-to-end tests. `project` gives the screen point of a resource
 * where a click reaches it: with `candidates`, the first of them not hidden behind
 * something else (objects carry their resource in `userData.resourceId`).
 */
export function TestProbe({
  locate,
  candidates,
}: {
  locate: (id: string) => Vector3 | null;
  candidates?: (id: string) => Vector3[];
}) {
  const camera = useThree((s) => s.camera);
  const gl = useThree((s) => s.gl);
  const scene = useThree((s) => s.scene);
  const canvas = gl.domElement;
  const frames = useRef(0);
  useFrame(() => {
    frames.current += 1;
  });
  useEffect(() => {
    if (!import.meta.env.DEV) return;
    const probe = {
      /** Rendered frames, materials whose shader disagrees with their maps, hatched
       * and invisible-but-drawn meshes (review M8b). */
      stats() {
        let mismatched = 0;
        let hatched = 0;
        let invisible = 0;
        scene.traverseVisible((o) => {
          const mesh = o as Partial<Mesh>;
          const raw = mesh.material;
          if (mesh.isMesh !== true || !raw || Array.isArray(raw)) return;
          const material = raw as Material & { map?: Texture | null; emissiveMap?: Texture | null };
          if (material.opacity === 0) invisible += 1;
          if (material.map) hatched += 1;
          const program = (gl.properties.get(material) as { currentProgram?: { getUniforms: () => { map: object } } })
            .currentProgram;
          if (!program) return;
          const uniforms = program.getUniforms().map;
          for (const key of ["map", "emissiveMap"] as const) {
            if (Boolean(material[key]) !== key in uniforms) mismatched += 1;
          }
        });
        return { frames: frames.current, mismatched, hatched, invisible, shadows: gl.shadowMap.enabled };
      },
      project(id: string): { x: number; y: number } | null {
        const p = locate(id);
        if (!p) return null;
        camera.updateMatrixWorld();
        const ray = new Raycaster();
        const owner = (o: Object3D | null): unknown => {
          for (let at = o; at; at = at.parent) {
            if (at.userData.resourceId !== undefined) return at.userData.resourceId;
          }
          return undefined;
        };
        const visible = (candidates?.(id) ?? []).find((c) => {
          const ndc = c.clone().project(camera);
          if (Math.abs(ndc.x) > 1 || Math.abs(ndc.y) > 1) return false;
          ray.setFromCamera(new Vector2(ndc.x, ndc.y), camera);
          const first = ray.intersectObjects(scene.children, true).find((hit) => (hit.object as Partial<Mesh>).isMesh);
          return first !== undefined && owner(first.object) === id;
        });
        const v = (visible ?? p).clone().project(camera);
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
  }, [locate, candidates, camera, canvas, gl, scene]);
  return null;
}
