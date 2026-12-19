import type { RelationType, ResourceType, Status } from "../api/client";

/** Rows of a zone, front (closest to the viewer) to back. */
export const LAYERS = ["edge", "proxy", "service", "data", "infra"] as const;
export type Layer = (typeof LAYERS)[number];

export const LAYER_OF: Record<ResourceType, Layer> = {
  website: "edge",
  dns_record: "edge",
  certificate: "edge",
  proxy: "proxy",
  service: "service",
  container: "service",
  vm: "service",
  database: "data",
  host: "infra",
  network: "infra",
  device: "infra",
};

export const RESOURCE_TYPES = Object.keys(LAYER_OF) as ResourceType[];

export const TYPE_LABEL: Record<ResourceType, string> = {
  website: "Website",
  dns_record: "DNS record",
  certificate: "Certificate",
  proxy: "Proxy",
  service: "Service",
  container: "Container",
  vm: "VM",
  database: "Database",
  host: "Host",
  network: "Network",
  device: "Device",
};

export const STATUSES: Status[] = ["down", "degraded", "unknown", "healthy"];

export const STATUS_LABEL: Record<Status, string> = {
  healthy: "Healthy",
  degraded: "Degraded",
  down: "Down",
  unknown: "Unknown",
  none: "No status",
  misconfigured: "Misconfigured",
};

/** How an edge reads from either end. `from` depends on `to` (except member_of). */
export const RELATION_VERB: Record<RelationType, { out: string; in: string }> = {
  depends_on: { out: "depends on", in: "needed by" },
  runs_on: { out: "runs on", in: "hosts" },
  routes_to: { out: "routes to", in: "receives traffic from" },
  connects_to: { out: "connects to", in: "used by" },
  member_of: { out: "member of", in: "has member" },
};

/** Shown for resources without a zone (e.g. a mesh network spanning zones). */
export const SHARED_ZONE = "cross-zone";
