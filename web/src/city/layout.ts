import type { Relation, Resource, ResourceType } from "../api/client";
import { chain, composeProject, type Hierarchy, hierarchy } from "../topology/hierarchy";
import { SHARED_ZONE } from "../topology/layout";
import { LAYER_OF, LAYERS } from "../topology/vocabulary";

/**
 * The city (ADR 0018): one district per zone, in a grid; resources without a zone get a
 * district per source (a Docker host, a Proxmox cluster) instead of one heap, which is
 * only a way to draw them: their zone, and so who sees them (ADR 0020), is unchanged.
 *
 * Inside a district, what runs on what is shown (homelab test 2026-11-03): a Proxmox
 * node is the district (a zone with several nodes gets one per node), each guest a
 * block with its name, and the containers on the guest's Docker host stand in its
 * block, grouped by Compose project. A guest without Docker is a block of one
 * building. Blocks are sorted by size, with wider gaps between blocks than between
 * buildings. What runs on nothing and carries nothing (websites, DNS records,
 * certificates, devices) stands in rows by layer from the front (edge) to the back
 * (infra), as before. Pure and deterministic: the same inventory gives the same city.
 */
export const PER_ROW = 6;
export const LOT = 3.2;
/** Space between two rows of the same district. */
export const ROW_GAP = 3.4;
export const STREET = 4;
const PADDING = 1.4;
/** Between two blocks: clearly more than between two buildings of a block. */
export const BLOCK_GAP = 2.6;
/** A block's plate around its buildings. */
export const BLOCK_PAD = 0.5;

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
  /** The key of its block, if it stands in one. */
  block?: string;
  /** Position within its row; staggers the labels of neighbours. */
  slot: number;
  shape: Shape;
}

export interface District {
  /** Unique: the zone, or the source for resources without a zone (and the node). */
  key: string;
  /** Shown on the district: the zone's, the source's or the node's name. */
  name: string;
  /** The zone it stands for; null for resources without a zone. */
  zone: string | null;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

/** A guest (or a host of its own) and what runs on it. */
export interface Block {
  key: string;
  /** The guest's name, shown on the block. */
  name: string;
  /** The guest's id. */
  owner: string;
  district: string;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export interface City {
  lots: Map<string, Lot>;
  districts: District[];
  blocks: Block[];
  width: number;
  depth: number;
}

function compare(a: Resource, b: Resource): number {
  return a.type.localeCompare(b.type) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
}

/** Key prefix of the districts of resources without a zone (cannot be a zone name). */
const UNZONED = "\u0000";
/** Between a zone's key and its node's id, for a zone with several nodes. */
const NODE = "\u0001";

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

/** Rows of loose resources, front to back: each layer in rows of at most perRow. */
function rowsOf(members: readonly Resource[]): Resource[][] {
  const rows: Resource[][] = [];
  const width = perRow(members.length);
  for (const layer of LAYERS) {
    const inLayer = members.filter((r) => LAYER_OF[r.type] === layer).sort(compare);
    for (let i = 0; i < inLayer.length; i += width) rows.push(inLayer.slice(i, i + width));
  }
  return rows;
}

/** A node: something guests run on (a hypervisor), so each guest gets a block. */
function isNode(tree: Hierarchy, r: Resource, byId: ReadonlyMap<string, Resource>, kinds: ReadonlyMap<string, string>): boolean {
  const children = tree.children.get(r.id) ?? [];
  if (children.length === 0) return false;
  if (kinds.get(r.source_id) === "proxmox") return true;
  return children.some((c) => byId.get(c)?.type === "vm" || (tree.children.get(c)?.length ?? 0) > 0);
}

/** Order within a block: the guest first, then by Compose project, type and name. */
function inBlock(owner: string) {
  return (a: Resource, b: Resource) => {
    if (a.id === owner || b.id === owner) return a.id === owner ? -1 : 1;
    const pa = composeProject(a) ?? "￿";
    const pb = composeProject(b) ?? "￿";
    return pa.localeCompare(pb) || compare(a, b);
  };
}

/** Something laid out in a district: loose rows, or a guest's block. */
interface Piece {
  rows: Resource[][];
  width: number;
  depth: number;
  block: { owner: Resource } | null;
}

function piece(members: Resource[], owner: Resource | null): Piece {
  if (owner === null) {
    const rows = rowsOf(members);
    const columns = Math.max(1, ...rows.map((row) => row.length));
    return { rows, width: columns * LOT, depth: Math.max(1, rows.length) * ROW_GAP, block: null };
  }
  const sorted = [...members].sort(inBlock(owner.id));
  const columns = Math.max(1, Math.min(sorted.length, Math.ceil(Math.sqrt(sorted.length * 1.6))));
  const rows: Resource[][] = [];
  for (let i = 0; i < sorted.length; i += columns) rows.push(sorted.slice(i, i + columns));
  return { rows, width: columns * LOT, depth: rows.length * ROW_GAP, block: { owner } };
}

/** The pieces of one district: what stands loose, then the blocks, largest first. */
function piecesOf(
  members: readonly Resource[],
  tree: Hierarchy,
  byId: ReadonlyMap<string, Resource>,
  kinds: ReadonlyMap<string, string>,
): Piece[] {
  const here = new Set(members.map((r) => r.id));
  const groups = new Map<string, Resource[]>();
  const loose: Resource[] = [];
  for (const r of members) {
    const ids = chain(tree, r.id);
    const top = byId.get(ids[0] ?? r.id);
    const start = top && isNode(tree, top, byId, kinds) ? 1 : 0;
    // The block is that of the guest under the node, or of the top of the chain; the
    // nearest one in this district if that stands elsewhere.
    const owner = ids.slice(start).find((id) => here.has(id));
    if (owner === undefined) {
      loose.push(r); // the node itself
      continue;
    }
    const list = groups.get(owner);
    if (list) list.push(r);
    else groups.set(owner, [r]);
  }
  const blocks: Piece[] = [];
  for (const [ownerId, list] of groups) {
    const owner = byId.get(ownerId);
    const underNode = tree.parent.has(ownerId);
    if (!owner || (list.length === 1 && !underNode)) loose.push(...list); // carries nothing
    else blocks.push(piece(list, owner));
  }
  blocks.sort(
    (a, b) =>
      b.rows.flat().length - a.rows.flat().length ||
      (a.block?.owner.name ?? "").localeCompare(b.block?.owner.name ?? "") ||
      (a.block?.owner.id ?? "").localeCompare(b.block?.owner.id ?? ""),
  );
  if (loose.length === 0 && blocks.length === 1 && !tree.parent.has(blocks[0]?.block?.owner.id ?? "")) {
    // One host and what runs on it is the whole district: the district is its block.
    return [piece([...members], null)];
  }
  return loose.length > 0 ? [piece(loose, null), ...blocks] : blocks;
}

interface Placed {
  piece: Piece;
  x: number;
  z: number;
}

/** Pieces in shelves, front to back, about as wide as deep. */
function pack(pieces: readonly Piece[]): { placed: Placed[]; width: number; depth: number } {
  if (pieces.length === 0) return { placed: [], width: LOT, depth: ROW_GAP };
  const area = pieces.reduce((sum, p) => sum + (p.width + BLOCK_GAP) * (p.depth + BLOCK_GAP), 0);
  const target = Math.max(...pieces.map((p) => p.width), Math.sqrt(area) * 1.15);
  const shelves: { items: Placed[]; depth: number }[] = [];
  let x = 0;
  let shelf: { items: Placed[]; depth: number } | null = null;
  for (const p of pieces) {
    if (shelf === null || (x > 0 && x + p.width > target)) {
      shelf = { items: [], depth: 0 };
      shelves.push(shelf);
      x = 0;
    }
    shelf.items.push({ piece: p, x, z: 0 });
    shelf.depth = Math.max(shelf.depth, p.depth);
    x += p.width + BLOCK_GAP;
  }
  const width = Math.max(...shelves.map((s) => s.items.reduce((w, i) => Math.max(w, i.x + i.piece.width), 0)));
  const depth = shelves.reduce((d, s) => d + s.depth, 0) + BLOCK_GAP * (shelves.length - 1);
  // The first shelf at the front (largest z), as the layers.
  let z = depth;
  const placed: Placed[] = [];
  for (const s of shelves) {
    z -= s.depth;
    for (const item of s.items) placed.push({ ...item, z: z + s.depth - item.piece.depth });
    z -= BLOCK_GAP;
  }
  return { placed, width, depth };
}

export function cityLayout(
  resources: readonly Resource[],
  declared: readonly string[] = [],
  relations: readonly Relation[] = [],
  /** Source id -> name: without it, everything without a zone shares one district. */
  sourceNames: ReadonlyMap<string, string> = new Map(),
  /** Source id -> kind: a Proxmox node is a district even if no guest runs Docker. */
  sourceKinds: ReadonlyMap<string, string> = new Map(),
): City {
  const leaning = dependents(relations);
  const tree = hierarchy(resources, relations);
  const byId = new Map(resources.map((r) => [r.id, r]));
  const byZone = new Map<string, Resource[]>();
  for (const name of declared) byZone.set(name, []);
  for (const r of resources) {
    const source = sourceNames.get(r.source_id);
    const zone = r.zone ?? `${UNZONED}${source ?? SHARED_ZONE}`;
    const list = byZone.get(zone);
    if (list) list.push(r);
    else byZone.set(zone, [r]);
  }
  // A zone with several nodes: a district per node, and one for the rest.
  const districtOf = new Map<string, { base: string; name: string }>();
  for (const [zone, members] of [...byZone].sort(([a], [b]) => zoneOrder(a, b))) {
    const nodes = members.filter((r) => !tree.parent.has(r.id) && isNode(tree, r, byId, sourceKinds));
    const here = new Set(members.map((r) => r.id));
    const own = zone.startsWith(UNZONED) ? zone.slice(UNZONED.length) : zone;
    if (nodes.length < 2) {
      districtOf.set(zone, { base: zone, name: own });
      continue;
    }
    const rest: Resource[] = [];
    for (const r of members) {
      const root = tree.root(r.id);
      if (nodes.some((n) => n.id === root) && here.has(root)) {
        const key = `${zone}${NODE}${root}`;
        if (!districtOf.has(key)) districtOf.set(key, { base: zone, name: byId.get(root)?.name ?? own });
        const list = byZone.get(key);
        if (list) list.push(r);
        else byZone.set(key, [r]);
      } else rest.push(r);
    }
    byZone.set(zone, rest);
    if (rest.length > 0 || declared.includes(zone)) districtOf.set(zone, { base: zone, name: own });
    else byZone.delete(zone);
  }
  const keys = [...byZone.keys()]
    .filter((k) => districtOf.has(k))
    .sort((a, b) => {
      const da = districtOf.get(a);
      const db = districtOf.get(b);
      return (
        zoneOrder(da?.base ?? a, db?.base ?? b) ||
        Number(a.includes(NODE)) - Number(b.includes(NODE)) ||
        (da?.name ?? "").localeCompare(db?.name ?? "", undefined, { numeric: true }) ||
        a.localeCompare(b)
      );
    });
  const laid = keys.map((key) => ({ key, ...pack(piecesOf(byZone.get(key) ?? [], tree, byId, sourceKinds)) }));

  // Districts in a grid, in order; every grid row as deep as its deepest district.
  const columns = Math.max(1, Math.ceil(Math.sqrt(laid.length)));
  const lots = new Map<string, Lot>();
  const districts: District[] = [];
  const blocks: Block[] = [];
  let z0 = 0;
  for (let start = 0; start < laid.length; start += columns) {
    const gridRow = laid.slice(start, start + columns);
    const rowDepth = Math.max(...gridRow.map((d) => d.depth));
    let x0 = 0;
    for (const d of gridRow) {
      const top = z0 + rowDepth - d.depth; // aligned at the front
      for (const { piece: p, x, z } of d.placed) {
        const blockKey = p.block ? `${d.key}/${p.block.owner.id}` : undefined;
        p.rows.forEach((row, index) => {
          const offset = p.block ? 0 : (p.width - row.length * LOT) / 2;
          // The first row is at the front (largest z), as in the topology view.
          const rz = top + z + p.depth - (index + 0.5) * ROW_GAP;
          row.forEach((r, slot) => {
            const base = SHAPE[r.type];
            const shape = { ...base, h: base.h * stature(leaning.get(r.id) ?? 0) };
            lots.set(r.id, { x: x0 + x + offset + (slot + 0.5) * LOT, z: rz, district: d.key, block: blockKey, slot, shape });
          });
        });
        if (p.block && blockKey) {
          blocks.push({
            key: blockKey,
            name: p.block.owner.name,
            owner: p.block.owner.id,
            district: d.key,
            minX: x0 + x - BLOCK_PAD,
            maxX: x0 + x + p.width + BLOCK_PAD,
            minZ: top + z - BLOCK_PAD,
            maxZ: top + z + p.depth + BLOCK_PAD,
          });
        }
      }
      const info = districtOf.get(d.key);
      const base = info?.base ?? d.key;
      const unzoned = base.startsWith(UNZONED);
      districts.push({
        key: d.key,
        name: info?.name ?? d.key,
        zone: unzoned ? null : base,
        minX: x0 - PADDING,
        maxX: x0 + d.width + PADDING,
        minZ: z0 - PADDING,
        maxZ: z0 + rowDepth + PADDING,
      });
      x0 += d.width + 2 * PADDING + STREET;
    }
    z0 += rowDepth + 2 * PADDING + STREET;
  }
  if (districts.length === 0) return { lots, districts, blocks, width: 0, depth: 0 };

  // Centred on the origin.
  const minX = Math.min(...districts.map((d) => d.minX));
  const maxX = Math.max(...districts.map((d) => d.maxX));
  const minZ = Math.min(...districts.map((d) => d.minZ));
  const maxZ = Math.max(...districts.map((d) => d.maxZ));
  const dx = (minX + maxX) / 2;
  const dz = (minZ + maxZ) / 2;
  for (const [id, lot] of lots) lots.set(id, { ...lot, x: lot.x - dx, z: lot.z - dz });
  for (const box of [...districts, ...blocks]) {
    box.minX -= dx;
    box.maxX -= dx;
    box.minZ -= dz;
    box.maxZ -= dz;
  }
  return { lots, districts, blocks, width: maxX - minX, depth: maxZ - minZ };
}
