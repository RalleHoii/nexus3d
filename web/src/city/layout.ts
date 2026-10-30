import type { Relation, Resource, ResourceType } from "../api/client";
import { SHARED_ZONE } from "../topology/layout";
import { LAYER_OF, LAYERS } from "../topology/vocabulary";

/**
 * The city (ADR 0018): one district per zone, in a grid; resources without a zone get a
 * district per source (a Docker host, a Proxmox cluster) instead of one heap, which is
 * only a way to draw them: their zone, and so who sees them (ADR 0020), is unchanged.
 * Inside, rows of buildings
 * by layer from the front (edge) to the back (infra). A row holds at most
 * `PER_ROW` buildings (more in a large district, so it stays roughly square), then
 * the layer continues in a second row behind it. Pure and
 * deterministic: the same inventory gives the same city.
 */
export const PER_ROW = 6;
export const LOT = 3.2;
/** Space between two rows of the same district. */
export const ROW_GAP = 3.4;
export const STREET = 4;
const PADDING = 1.4;

/** The shape of a building: footprint (width, depth) and height, by type. */
export interface Shape {
  w: number;
  d: number;
  h: number;
}

export const SHAPE: Record<ResourceType, Shape> = {
  website: { w: 0.9, d: 0.9, h: 5.4 }, // a slim lighthouse
  dns_record: { w: 1.1, d: 1.1, h: 4.4 }, // a lattice mast
  certificate: { w: 2.0, d: 1.5, h: 1.4 }, // a pavilion
  proxy: { w: 2.7, d: 1.3, h: 3.0 }, // a gate
  service: { w: 1.8, d: 1.8, h: 4.4 }, // a tower
  container: { w: 1.5, d: 1.5, h: 3.4 }, // a smaller tower
  vm: { w: 2.2, d: 2.0, h: 2.6 }, // a block
  database: { w: 2.0, d: 2.0, h: 3.0 }, // a silo
  host: { w: 2.9, d: 2.2, h: 2.2 }, // a hall with an antenna
  network: { w: 2.7, d: 1.0, h: 0.6 }, // a low switch yard
  device: { w: 1.3, d: 1.0, h: 1.6 }, // a cabinet
};

/** What many depend on stands taller: up to 2.2 times its type's height. */
export function stature(dependents: number): number {
  return 1 + Math.min(1.2, 0.4 * Math.log2(1 + dependents));
}

/** How many depend on each resource (every relation but membership). */
export function dependents(relations: readonly Relation[]): Map<string, number> {
  const count = new Map<string, number>();
  for (const r of relations) {
    if (r.type === "member_of" || r.from_id === r.to_id) continue;
    count.set(r.to_id, (count.get(r.to_id) ?? 0) + 1);
  }
  return count;
}

export interface Lot {
  x: number;
  z: number;
  /** The key of its district. */
  district: string;
  /** Position within its row; staggers the labels of neighbours. */
  slot: number;
  shape: Shape;
}

export interface District {
  /** Unique: the zone, or the source for resources without a zone. */
  key: string;
  /** Shown on the district: the zone's or the source's name. */
  name: string;
  /** The zone it stands for; null for resources without a zone. */
  zone: string | null;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export interface City {
  lots: Map<string, Lot>;
  districts: District[];
  width: number;
  depth: number;
}

function compare(a: Resource, b: Resource): number {
  return a.type.localeCompare(b.type) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
}

/** Key prefix of the districts of resources without a zone (cannot be a zone name). */
const UNZONED = "\u0000";

/** Zones first, in natural order; then the districts of sources without a zone. */
function zoneOrder(a: string, b: string): number {
  const ua = a.startsWith(UNZONED);
  const ub = b.startsWith(UNZONED);
  if (ua !== ub) return ua ? 1 : -1;
  return a.localeCompare(b, undefined, { numeric: true });
}


/** Buildings per row: PER_ROW, or about the square root of a large district. */
export function perRow(count: number): number {
  return Math.max(PER_ROW, Math.ceil(Math.sqrt(count)));
}

/** Rows of one district, front to back: each layer in rows of at most perRow. */
function rowsOf(members: readonly Resource[]): Resource[][] {
  const rows: Resource[][] = [];
  const width = perRow(members.length);
  for (const layer of LAYERS) {
    const inLayer = members.filter((r) => LAYER_OF[r.type] === layer).sort(compare);
    for (let i = 0; i < inLayer.length; i += width) rows.push(inLayer.slice(i, i + width));
  }
  return rows;
}

export function cityLayout(
  resources: readonly Resource[],
  declared: readonly string[] = [],
  relations: readonly Relation[] = [],
  /** Source id -> name: without it, everything without a zone shares one district. */
  sourceNames: ReadonlyMap<string, string> = new Map(),
): City {
  const leaning = dependents(relations);
  const byZone = new Map<string, Resource[]>();
  for (const name of declared) byZone.set(name, []);
  for (const r of resources) {
    const source = sourceNames.get(r.source_id);
    const zone = r.zone ?? `${UNZONED}${source ?? SHARED_ZONE}`;
    const list = byZone.get(zone);
    if (list) list.push(r);
    else byZone.set(zone, [r]);
  }
  const names = [...byZone.keys()].sort(zoneOrder);
  const blocks = names.map((name) => {
    const rows = rowsOf(byZone.get(name) ?? []);
    const columns = Math.max(1, ...rows.map((row) => row.length));
    return {
      name,
      rows,
      width: columns * LOT,
      depth: Math.max(1, rows.length) * ROW_GAP,
    };
  });

  // Districts in a grid, natural order; every grid row as deep as its deepest district.
  const columns = Math.max(1, Math.ceil(Math.sqrt(blocks.length)));
  const lots = new Map<string, Lot>();
  const districts: District[] = [];
  let z0 = 0;
  for (let start = 0; start < blocks.length; start += columns) {
    const gridRow = blocks.slice(start, start + columns);
    const rowDepth = Math.max(...gridRow.map((b) => b.depth));
    let x0 = 0;
    for (const block of gridRow) {
      block.rows.forEach((row, index) => {
        const offset = (block.width - row.length * LOT) / 2;
        // The first row is at the front (largest z), as in the topology view.
        const z = z0 + rowDepth - (index + 0.5) * ROW_GAP;
        row.forEach((r, slot) => {
          const base = SHAPE[r.type];
          const shape = { ...base, h: base.h * stature(leaning.get(r.id) ?? 0) };
          lots.set(r.id, { x: x0 + offset + (slot + 0.5) * LOT, z, district: block.name, slot, shape });
        });
      });
      const unzoned = block.name.startsWith(UNZONED);
      districts.push({
        key: block.name,
        name: unzoned ? block.name.slice(UNZONED.length) : block.name,
        zone: unzoned ? null : block.name,
        minX: x0 - PADDING,
        maxX: x0 + block.width + PADDING,
        minZ: z0 - PADDING,
        maxZ: z0 + rowDepth + PADDING,
      });
      x0 += block.width + 2 * PADDING + STREET;
    }
    z0 += rowDepth + 2 * PADDING + STREET;
  }
  if (districts.length === 0) return { lots, districts, width: 0, depth: 0 };

  // Centred on the origin.
  const minX = Math.min(...districts.map((d) => d.minX));
  const maxX = Math.max(...districts.map((d) => d.maxX));
  const minZ = Math.min(...districts.map((d) => d.minZ));
  const maxZ = Math.max(...districts.map((d) => d.maxZ));
  const dx = (minX + maxX) / 2;
  const dz = (minZ + maxZ) / 2;
  for (const [id, lot] of lots) lots.set(id, { ...lot, x: lot.x - dx, z: lot.z - dz });
  for (const d of districts) {
    d.minX -= dx;
    d.maxX -= dx;
    d.minZ -= dz;
    d.maxZ -= dz;
  }
  return { lots, districts, width: maxX - minX, depth: maxZ - minZ };
}
