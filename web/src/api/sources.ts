import type { Source } from "./client";

/** A source without resources (one by hand whose objects were all deleted) is left out,
 * unless it cannot be read or was never read: then it is what one needs to see (live
 * test 2026-12-19). */
export function listed(source: Source): boolean {
  return source.resource_count > 0 || source.last_sync_error !== null || source.last_sync_at === null;
}
