import type { components } from "./schema";

type Schemas = components["schemas"];
export type Health = Schemas["Health"];
export type Source = Schemas["SourceView"];
export type Resource = Schemas["ResourceView"];
export type ResourceDetail = Schemas["ResourceDetailView"];
export type Relation = Schemas["RelationView"];
export type Signal = Schemas["SignalView"];
export type Topology = Schemas["TopologyView"];
export type Status = Schemas["Status"];
export type ResourceType = Schemas["ResourceType"];
export type RelationType = Schemas["RelationType"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new ApiError(response.status, `GET ${path} failed: HTTP ${String(response.status)}`);
  }
  return (await response.json()) as T;
}

export const api = {
  health: (signal?: AbortSignal) => getJson<Health>("/api/v1/health", signal),
  sources: (signal?: AbortSignal) => getJson<Source[]>("/api/v1/sources", signal),
  topology: (signal?: AbortSignal) => getJson<Topology>("/api/v1/topology", signal),
  resource: (id: string, signal?: AbortSignal) =>
    getJson<ResourceDetail>(`/api/v1/resources/${encodeURIComponent(id)}`, signal),
};
