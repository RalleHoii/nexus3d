import type { Resource, ResourceType } from "../api/client";
import { SHARED_ZONE } from "../topology/layout";
import { LAYER_OF, LAYERS } from "../topology/vocabulary";

/**
 * The city (ADR 0018): one district per zone, in a grid; inside, rows of buildings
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
  website: { w: 0.7, d: 0.7, h: 3.4 }, // a slim lighthouse
  dns_record: { w: 0.9, d: 0.9, h: 2.6 }, // a lattice mast
  certificate: { w: 1.6, d: 1.2, h: 0.8 }, // a pavilion
  proxy: { w: 2.2, d: 1.0, h: 1.8 }, // a gate
  service: { w: 1.4, d: 1.4, h: 2.6 }, // a tower
  container: { w: 1.2, d: 1.2, h: 2.0 }, // a smaller tower
  vm: { w: 1.8, d: 1.6, h: 1.6 }, // a block
  database: { w: 1.6, d: 1.6, h: 1.8 }, // a silo
  host: { w: 2.4, d: 1.8, h: 1.4 }, // a hall with an antenna
  network: { w: 2.2, d: 0.8, h: 0.4 }, // a low switch yard
  device: { w: 1.0, d: 0.8, h: 1.0 }, // a cabinet
};

export interface Lot {
  x: number;
  z: number;
  /** Position within its row; staggers the labels of neighbours. */
  slot: number;
  shape: Shape;
}

export interface District {
  name: string;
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

function zoneOrder(a: string, b: string): number {
  if (a === SHARED_ZONE) return 1;
  if (b === SHARED_ZONE) return -1;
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

export function cityLayout(resources: readonly Resource[], declared: readonly string[] = []): City {
  const byZone = new Map<string, Resource[]>();
  for (const name of declared) byZone.set(name, []);
  for (const r of resources) {
    const zone = r.zone ?? SHARED_ZONE;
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
          lots.set(r.id, { x: x0 + offset + (slot + 0.5) * LOT, z, slot, shape: SHAPE[r.type] });
        });
      });
      districts.push({
        name: block.name,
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
