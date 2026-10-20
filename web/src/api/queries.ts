import { useQuery } from "@tanstack/react-query";

import { api } from "./client";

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
