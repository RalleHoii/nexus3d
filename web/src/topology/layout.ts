import type { Relation, Resource } from "../api/client";
import { chain, hierarchy } from "./hierarchy";
import { LAYER_OF, LAYERS } from "./vocabulary";

export const SPACING = 2.8;
export const LAYER_GAP = 3.2;
export const ZONE_GAP = 3;
const ZONE_PADDING = 1;

/** Label used for resources without a zone (e.g. a mesh network spanning zones). */
export const SHARED_ZONE = "cross-zone";

export interface Point {
  x: number;
  z: number;
  /** Position within its row; used to stagger labels of neighbours. */
  slot: number;
}

export interface ZoneBox {
  name: string;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export interface Layout {
  positions: Map<string, Point>;
  zones: ZoneBox[];
  width: number;
  depth: number;
}

/** Sorting key within a row: by type and name, under what it runs on, so the
 * containers of one guest stand next to it (homelab test 2026-11-03), as in the city
 * and the list. */
function treeKeys(resources: readonly Resource[], relations: readonly Relation[]): Map<string, string[]> {
  const byId = new Map(resources.map((r) => [r.id, r]));
  const tree = hierarchy(resources, relations);
  const own = (id: string) => {
    const r = byId.get(id);
    return r ? [r.type, r.name, r.id] : [id];
  };
  return new Map(resources.map((r) => [r.id, chain(tree, r.id).flatMap(own)]));
}

function byKeys(a: readonly string[], b: readonly string[]): number {
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    const order = (a[i] ?? "").localeCompare(b[i] ?? "");
    if (order !== 0) return order;
  }
  return a.length - b.length;
}

/**
 * Deterministic layout. Zones are arranged in a grid of ceil(sqrt(n)) columns
 * (natural sort order, shared zone last); within a zone there is one row per layer
 * from edge (front) to infra (back). The same input always yields the same
 * positions, so the picture stays stable across refreshes.
 */
export function computeLayout(
  resources: readonly Resource[],
  declared: readonly string[] = [],
  relations: readonly Relation[] = [],
): Layout {
  const keys = treeKeys(resources, relations);
  const compare = (a: Resource, b: Resource) => byKeys(keys.get(a.id) ?? [], keys.get(b.id) ?? []);
  const byZone = new Map<string, Resource[]>();
  // Declared zones are drawn also while empty, so a new zone can be seen and filled.
  for (const name of declared) byZone.set(name, []);
  for (const r of resources) {
    const zone = r.zone ?? SHARED_ZONE;
    const list = byZone.get(zone);
    if (list) list.push(r);
    else byZone.set(zone, [r]);
  }
  const zoneNames = [...byZone.keys()].sort((a, b) => {
    if (a === SHARED_ZONE) return 1;
    if (b === SHARED_ZONE) return -1;
    return a.localeCompare(b, undefined, { numeric: true });
  });

  const positions = new Map<string, Point>();
  const zones: ZoneBox[] = [];
  const zoneDepth = (LAYERS.length - 1) * LAYER_GAP;
  const columns = Math.max(1, Math.ceil(Math.sqrt(zoneNames.length)));
  let cursorX = 0;

  // Rows of the grid are filled left to right; each grid row has the same depth.
  let maxRight = 0;
  zoneNames.forEach((name, index) => {
    const gridColumn = index % columns;
    const gridRow = Math.floor(index / columns);
    if (gridColumn === 0) cursorX = 0;
    // Grid row 0 is at the back, so zones read left to right, top to bottom on screen.
    const baseZ = gridRow * (zoneDepth + 2 * ZONE_PADDING + ZONE_GAP);

    const members = byZone.get(name) ?? [];
    const rows = LAYERS.map((layer) =>
      members.filter((r) => LAYER_OF[r.type] === layer).sort(compare),
    );
    const width = Math.max(1, ...rows.map((row) => row.length)) * SPACING;

    rows.forEach((row, layerIndex) => {
      const offset = (width - row.length * SPACING) / 2;
      const z = baseZ + (LAYERS.length - 1 - layerIndex) * LAYER_GAP;
      row.forEach((r, slot) => {
        positions.set(r.id, { x: cursorX + offset + (slot + 0.5) * SPACING, z, slot });
      });
    });

    zones.push({
      name,
      minX: cursorX - ZONE_PADDING,
      maxX: cursorX + width + ZONE_PADDING,
      minZ: baseZ - ZONE_PADDING,
      maxZ: baseZ + zoneDepth + ZONE_PADDING,
    });
    maxRight = Math.max(maxRight, cursorX + width + ZONE_PADDING);
    cursorX += width + 2 * ZONE_PADDING + ZONE_GAP;
  });

  if (zones.length === 0) return { positions, zones, width: 0, depth: 0 };

  // Centre the bounding box on the origin.
  const minX = Math.min(...zones.map((z) => z.minX));
  const minZ = Math.min(...zones.map((z) => z.minZ));
  const maxZ = Math.max(...zones.map((z) => z.maxZ));
  const dx = (minX + maxRight) / 2;
  const dz = (minZ + maxZ) / 2;
  for (const [id, p] of positions) positions.set(id, { ...p, x: p.x - dx, z: p.z - dz });
  for (const zone of zones) {
    zone.minX -= dx;
    zone.maxX -= dx;
    zone.minZ -= dz;
    zone.maxZ -= dz;
  }

  return { positions, zones, width: maxRight - minX, depth: maxZ - minZ };
}
