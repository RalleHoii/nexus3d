import type { Relation, Resource, ResourceType, Topology } from "../api/client";
import { RESOURCE_TYPES } from "./vocabulary";

/** Deterministic synthetic topology for the performance harness (dev only). */
export function syntheticTopology(count: number): Topology {
  const zones = Math.max(1, Math.round(count / 25));
  const resources: Resource[] = [];
  const relations: Relation[] = [];
  const statuses = ["healthy", "healthy", "healthy", "healthy", "degraded", "down", "unknown"] as const;
  for (let i = 0; i < count; i++) {
    const type: ResourceType = RESOURCE_TYPES[i % RESOURCE_TYPES.length] ?? "container";
    const id = `00000000-0000-7000-8000-${i.toString().padStart(12, "0")}`;
    resources.push({
      id,
      source_id: "synthetic",
      external_id: `r${String(i)}`,
      type,
      name: `${type}-${String(i)}`,
      zone: `zone-${String(i % zones)}`,
      attributes: {},
      status: statuses[i % statuses.length] ?? "healthy",
      stale: false,
      simulated: false,
      flapping: false, unconfirmed: false,
      last_seen_at: "2026-01-01T00:00:00Z",
    });
    if (i > 0) {
      relations.push({
        id: `rel-${String(i)}`,
        type: "depends_on",
        origin: "discovered",
        from_id: id,
        to_id: resources[Math.floor(i / 2)]?.id ?? id,
      });
    }
  }
  return { generated_at: "2026-01-01T00:00:00Z", resources, relations, truncated: false };
}
