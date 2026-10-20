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
export type Incident = Schemas["IncidentView"];
export type IncidentDetail = Schemas["IncidentDetailView"];
export type TimelineEvent = Schemas["EventView"];
export type EventPage = Schemas["EventPage"];
export type Simulation = Schemas["SimulationView"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(
  method: "GET" | "PUT" | "DELETE",
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(path, { method, signal, headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      `${method} ${path} failed: HTTP ${String(response.status)}`,
    );
  }
  return (await response.json()) as T;
}

function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request<T>("GET", path, signal);
}

/** null when the backend has simulation switched off (HTTP 404). */
async function getSimulation(signal?: AbortSignal): Promise<Simulation | null> {
  try {
    return await getJson<Simulation>("/api/v1/simulation", signal);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

const fault = (name: string) => `/api/v1/simulation/faults/${encodeURIComponent(name)}`;

export const api = {
  health: (signal?: AbortSignal) => getJson<Health>("/api/v1/health", signal),
  sources: (signal?: AbortSignal) => getJson<Source[]>("/api/v1/sources", signal),
  topology: (signal?: AbortSignal) => getJson<Topology>("/api/v1/topology", signal),
  resource: (id: string, signal?: AbortSignal) =>
    getJson<ResourceDetail>(`/api/v1/resources/${encodeURIComponent(id)}`, signal),
  openIncidents: (signal?: AbortSignal) =>
    getJson<Incident[]>("/api/v1/incidents?state=open", signal),
  incident: (id: string, signal?: AbortSignal) =>
    getJson<IncidentDetail>(`/api/v1/incidents/${encodeURIComponent(id)}`, signal),
  events: (signal?: AbortSignal) => getJson<EventPage>("/api/v1/events?limit=100", signal),
  simulation: getSimulation,
  activateFault: (name: string) => request<Simulation>("PUT", fault(name)),
  deactivateFault: (name: string) => request<Simulation>("DELETE", fault(name)),
  clearFaults: () => request<Simulation>("DELETE", "/api/v1/simulation/faults"),
};
