import type { QueryClient } from "@tanstack/react-query";

/**
 * Load `keys` again after a change. A first load still under way is cancelled first:
 * invalidating would otherwise wait for it and show what it read before the change.
 */
export function reload(client: QueryClient, keys: readonly string[]): void {
  for (const key of keys) {
    void client
      .cancelQueries({ queryKey: [key] })
      .then(() => client.invalidateQueries({ queryKey: [key] }));
  }
}
