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

/** Names of channels, rules and hosts. Browsers compile `pattern` with the `v` flag, in
 * which an unescaped "-" in a class is an error: the whole pattern is then ignored. */
export const NAME_PATTERN = "[a-z0-9][a-z0-9\\-]{0,62}";
export const NAME_HINT = "Lowercase letters, digits and dashes, starting with a letter or digit";

/** A name as typed, made fit: lowercase, spaces as dashes ("Home Lab" -> "home-lab"). */
export function nameInput(value: string): string {
  return value.toLowerCase().replace(/\s+/g, "-");
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.detail) return error.detail;
    if (error.status === 409) return "This setting is fixed by the server's configuration.";
  }
  return "Saving failed. Check the connection and try again.";
}

export const inputClass =
  "w-full rounded-md border border-line-control bg-bg px-3 py-2 text-sm focus:border-ember focus:outline-none focus:ring-1 focus:ring-ember";

