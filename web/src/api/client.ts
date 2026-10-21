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
export type SessionInfo = Schemas["SessionView"];
export type AuditEvent = Schemas["AuditEventView"];
export type AuditPage = Schemas["AuditPage"];
export type Run = Schemas["RunView"];
export type RunDetail = Schemas["RunDetailView"];
export type Evidence = Schemas["EvidenceView"];
export type Report = Schemas["Report"];
export type TargetKind = Schemas["TargetKind"];
export type AssistantInfo = Schemas["AssistantInfo"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// CSRF token of the current session; sent with every state-changing request.
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

async function request<T>(
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  signal?: AbortSignal,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method,
    signal,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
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
  session: (signal?: AbortSignal) => getJson<SessionInfo>("/api/v1/auth/session", signal),
  login: (username: string, password: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/login", undefined, { username, password }),
  setup: (token: string, username: string, password: string) =>
    request<SessionInfo>("POST", "/api/v1/auth/setup", undefined, { token, username, password }),
  logout: () => request<SessionInfo>("POST", "/api/v1/auth/logout"),
  startDiagnosis: (targetKind: TargetKind, targetId: string, useAssistant: boolean) =>
    request<Run>("POST", "/api/v1/diagnoses", undefined, {
      target_kind: targetKind,
      target_id: targetId,
      use_assistant: useAssistant,
    }),
  assistant: (signal?: AbortSignal) =>
    getJson<AssistantInfo>("/api/v1/diagnoses/assistant", signal),
  diagnosis: (id: string, signal?: AbortSignal) =>
    getJson<RunDetail>(`/api/v1/diagnoses/${encodeURIComponent(id)}`, signal),
  diagnosesFor: (targetId: string, signal?: AbortSignal) =>
    getJson<Run[]>(`/api/v1/diagnoses?limit=5&target_id=${encodeURIComponent(targetId)}`, signal),
  cancelDiagnosis: (id: string) =>
    request<Run>("POST", `/api/v1/diagnoses/${encodeURIComponent(id)}/cancel`),
  audit: (cursor: string | null, signal?: AbortSignal) =>
    getJson<AuditPage>(
      `/api/v1/audit?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
      signal,
    ),
};
