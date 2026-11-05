import type { Relation, Resource } from "../api/client";
import { cityLayout } from "../city/layout";

export { SHARED_ZONE } from "./vocabulary";

export interface Point {
  x: number;
  z: number;
  /** Position within its row; used to stagger labels of neighbours. */
  slot: number;
}

export interface ZoneBox {
  /** Unique: the zone, or the source (and node) for resources without a zone. */
  key: string;
  /** Shown on the zone: the zone's, the source's or the node's name. */
  name: string;
  /** The zone it stands for; null for resources without a zone. */
  zone: string | null;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

export interface Layout {
  positions: Map<string, Point>;
  zones: ZoneBox[];
  /** A guest and what runs on it, as in the city. */
  blocks: { key: string; name: string; minX: number; maxX: number; minZ: number; maxZ: number }[];
  width: number;
  depth: number;
}

/**
 * Deterministic layout, the same as the city's (finding 10 of 2026-11-05: a node with
 * fifty containers was one long row): a zone per district (resources without a zone by
 * their source, not one "cross-zone" heap; several nodes in a zone each their own),
 * a block per guest with what runs on it, by Compose project; what runs on nothing in
 * rows by layer from edge (front) to infra (back). The same input always yields the
 * same positions, so the picture stays stable across refreshes.
 */
export function computeLayout(
  resources: readonly Resource[],
  declared: readonly string[] = [],
  relations: readonly Relation[] = [],
  sourceNames: ReadonlyMap<string, string> = new Map(),
  sourceKinds: ReadonlyMap<string, string> = new Map(),
): Layout {
  const city = cityLayout(resources, declared, relations, sourceNames, sourceKinds);
  const positions = new Map<string, Point>();
  for (const [id, lot] of city.lots) positions.set(id, { x: lot.x, z: lot.z, slot: lot.slot });
  return {
    positions,
    zones: city.districts.map((d) => ({ key: d.key, name: d.name, zone: d.zone, minX: d.minX, maxX: d.maxX, minZ: d.minZ, maxZ: d.maxZ })),
    blocks: city.blocks.map((b) => ({ key: b.key, name: b.name, minX: b.minX, maxX: b.maxX, minZ: b.minZ, maxZ: b.maxZ })),
    width: city.width,
    depth: city.depth,
  };
}
