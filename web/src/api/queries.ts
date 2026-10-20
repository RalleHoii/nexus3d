import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Simulation } from "./client";

// The event stream invalidates queries on change; polling is the fallback.
const REFRESH_MS = 15_000;

export function useTopology() {
  return useQuery({
    queryKey: ["topology"],
    queryFn: ({ signal }) => api.topology(signal),
    refetchInterval: REFRESH_MS,
  });
}

export function useSources() {
  return useQuery({
    queryKey: ["sources"],
    queryFn: ({ signal }) => api.sources(signal),
    refetchInterval: REFRESH_MS,
  });
}

export function useResource(id: string | null) {
  return useQuery({
    queryKey: ["resource", id],
    queryFn: ({ signal }) => api.resource(id ?? "", signal),
    enabled: id !== null,
    refetchInterval: REFRESH_MS,
  });
}

export function useOpenIncidents() {
  return useQuery({
    queryKey: ["incidents", "open"],
    queryFn: ({ signal }) => api.openIncidents(signal),
    refetchInterval: REFRESH_MS,
  });
}

export function useIncident(id: string | null) {
  return useQuery({
    queryKey: ["incident", id],
    queryFn: ({ signal }) => api.incident(id ?? "", signal),
    enabled: id !== null,
    refetchInterval: REFRESH_MS,
  });
}

export function useEvents() {
  return useQuery({
    queryKey: ["events"],
    queryFn: ({ signal }) => api.events(signal),
    refetchInterval: REFRESH_MS,
  });
}

export function useSimulation() {
  return useQuery({
    queryKey: ["simulation"],
    queryFn: ({ signal }) => api.simulation(signal),
    refetchInterval: REFRESH_MS,
  });
}

/** Everything that can change when the backend reports a new event. */
export const LIVE_QUERY_KEYS = [
  ["topology"],
  ["sources"],
  ["resource"],
  ["incidents"],
  ["incident"],
  ["events"],
  ["simulation"], // a simulation may be started from another tab or client
] as const;

export function useSimulationControl() {
  const client = useQueryClient();
  const onSuccess = (simulation: Simulation) => {
    client.setQueryData(["simulation"], simulation);
    for (const key of LIVE_QUERY_KEYS) void client.invalidateQueries({ queryKey: key });
  };
  return {
    activate: useMutation({ mutationFn: api.activateFault, onSuccess }),
    deactivate: useMutation({ mutationFn: api.deactivateFault, onSuccess }),
    clear: useMutation({ mutationFn: api.clearFaults, onSuccess }),
  };
}
