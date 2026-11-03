import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Rehearsal, type Simulation, type TargetKind } from "./client";

import { liveInterval, REFRESH_MS } from "./live";

// The event stream invalidates queries on change; polling is the fallback (fast only
// while the stream is down).

export function useTopology() {
  return useQuery({
    queryKey: ["topology"],
    queryFn: ({ signal }) => api.topology(signal),
    refetchInterval: liveInterval,
  });
}

export function useSources() {
  return useQuery({
    queryKey: ["sources"],
    queryFn: ({ signal }) => api.sources(signal),
    refetchInterval: liveInterval,
  });
}

export function useZones() {
  return useQuery({
    queryKey: ["zones"],
    queryFn: ({ signal }) => api.zones(signal),
    refetchInterval: REFRESH_MS,
  });
}

/** A resource's availability, statuses of the day and load (ADR 0030). */
export function useHistory(id: string | null) {
  return useQuery({
    queryKey: ["history", id],
    queryFn: ({ signal }) => api.history(id ?? "", signal),
    enabled: id !== null,
    refetchInterval: 60_000,
    retry: false,
  });
}

export function useChecks(id: string | null) {
  return useQuery({
    queryKey: ["resource-checks", id],
    queryFn: ({ signal }) => api.resourceChecks(id ?? "", signal),
    enabled: id !== null,
    refetchInterval: liveInterval,
  });
}

export function useResource(id: string | null) {
  return useQuery({
    queryKey: ["resource", id],
    queryFn: ({ signal }) => api.resource(id ?? "", signal),
    enabled: id !== null,
    refetchInterval: liveInterval,
  });
}

export function useOpenIncidents() {
  return useQuery({
    queryKey: ["incidents", "open"],
    queryFn: ({ signal }) => api.openIncidents(signal),
    refetchInterval: liveInterval,
  });
}

/** Resolved incidents, newest first, only while they are asked for. */
export function useResolvedIncidents(enabled: boolean) {
  return useQuery({
    queryKey: ["incidents", "resolved"],
    queryFn: ({ signal }) => api.resolvedIncidents(signal),
    refetchInterval: liveInterval,
    enabled,
  });
}

export function useIncident(id: string | null) {
  return useQuery({
    queryKey: ["incident", id],
    queryFn: ({ signal }) => api.incident(id ?? "", signal),
    enabled: id !== null,
    refetchInterval: liveInterval,
  });
}

export function useEvents() {
  return useQuery({
    queryKey: ["events"],
    queryFn: ({ signal }) => api.events(signal),
    refetchInterval: liveInterval,
  });
}

export function useSimulation() {
  return useQuery({
    queryKey: ["simulation"],
    queryFn: ({ signal }) => api.simulation(signal),
    refetchInterval: liveInterval,
  });
}

/** Whether a rehearsal runs (ADR 0028); 404 (simulation off) is no error to retry. */
export function useRehearsal() {
  return useQuery({
    queryKey: ["rehearsal"],
    queryFn: ({ signal }) => api.rehearsal(signal),
    refetchInterval: (query) => (query.state.data?.running ? 3000 : liveInterval()),
    retry: false,
  });
}

export function useScenarios(enabled: boolean) {
  return useQuery({
    queryKey: ["scenarios"],
    queryFn: ({ signal }) => api.scenarios(signal),
    enabled,
    retry: false,
  });
}

/** What resources use now, where a source reports it (ADR 0018). A plain list, so an
 * unchanged answer keeps its identity and the city does not render again. */
export function useLoad() {
  return useQuery({
    queryKey: ["load"],
    queryFn: async ({ signal }) => (await api.load(signal)).items,
    refetchInterval: REFRESH_MS,
    retry: false,
  });
}

/** What depends on a resource (ADR 0028): reads only, fresh on every change. */
export function useWhatIf(id: string | null) {
  return useQuery({
    queryKey: ["whatif", id],
    queryFn: () => api.whatIf(id ?? ""),
    enabled: id !== null,
    staleTime: 0,
    retry: false, // a resource gone or out of the area: 404 at once
  });
}

/** Start or stop a rehearsal; the views follow at once. */
export function useRehearsalControl() {
  const client = useQueryClient();
  const onSuccess = (rehearsal: Rehearsal) => {
    client.setQueryData(["rehearsal"], rehearsal);
    for (const key of LIVE_QUERY_KEYS) void client.invalidateQueries({ queryKey: key });
  };
  return {
    failure: useMutation({
      mutationFn: ({ id, minutes }: { id: string; minutes?: number }) => api.rehearseFailure(id, minutes),
      onSuccess,
    }),
    scenario: useMutation({ mutationFn: api.startScenario, onSuccess }),
    stop: useMutation({ mutationFn: api.stopRehearsal, onSuccess }),
  };
}

const ACTIVE_RUN_POLL_MS = 700;

export function useDiagnosis(id: string | null) {
  return useQuery({
    queryKey: ["diagnosis", id],
    queryFn: ({ signal }) => api.diagnosis(id ?? "", signal),
    enabled: id !== null,
    // Poll while the run is active; a finished run never changes.
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state === "queued" || state === "running" ? ACTIVE_RUN_POLL_MS : false;
    },
  });
}

export function useDiagnosesFor(targetId: string | null) {
  return useQuery({
    queryKey: ["diagnoses", targetId],
    queryFn: ({ signal }) => api.diagnosesFor(targetId ?? "", signal),
    enabled: targetId !== null,
  });
}

export function useAssistant() {
  return useQuery({
    queryKey: ["assistant"],
    queryFn: ({ signal }) => api.assistant(signal),
    // Saving settings refreshes it here; other browsers notice within a minute.
    staleTime: 60_000,
    refetchInterval: 60_000,
  });
}

/** AI is switched off in this console (ADR 0026): nothing of it is shown. Until the
 * server has said (or if it cannot be asked), nothing of it is shown either. */
export function useAiHidden(): boolean {
  const data = useAssistant().data;
  return data === undefined || data.switched_off;
}

export function useStartDiagnosis(onStarted: (runId: string) => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ kind, id, useAssistant }: { kind: TargetKind; id: string; useAssistant: boolean }) =>
      api.startDiagnosis(kind, id, useAssistant),
    onSuccess: (run) => {
      void client.invalidateQueries({ queryKey: ["diagnoses"] });
      onStarted(run.id);
    },
  });
}

export function useCancelDiagnosis() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.cancelDiagnosis,
    onSuccess: (run) => {
      void client.invalidateQueries({ queryKey: ["diagnosis", run.id] });
    },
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
  ["rehearsal"],
  ["whatif"], // relations change with the inventory
  ["alerts"],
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
