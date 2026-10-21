import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ApiError, type ConsoleSettings } from "../api/client";

/** Saves through `action`, then refreshes everything the settings affect. */
export function useSave<T>(action: (value: T) => Promise<ConsoleSettings>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: action,
    onSuccess: (settings) => {
      client.setQueryData(["settings"], settings);
      void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "settings" && q.queryKey[0] !== "session" });
    },
  });
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.detail) return error.detail;
    if (error.status === 409) return "This setting is fixed by the server's configuration.";
  }
  return "Saving failed. Check the connection and try again.";
}

export const inputClass =
  "w-full rounded-md border border-line bg-bg px-3 py-2 text-sm focus:border-line-strong focus:outline-none";

