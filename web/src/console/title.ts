import type { Resource } from "../api/client";

export function titleCounts(resources: readonly Resource[]): { down: number; degraded: number } {
  let down = 0;
  let degraded = 0;
  for (const r of resources) {
    if (r.status === "down") down += 1;
    else if (r.status === "degraded") degraded += 1;
  }
  return { down, degraded };
}

/** "(2 down) Nexus3d", "(1 degraded) Nexus3d", or just the name. */
export function pageTitle(down: number, degraded: number): string {
  if (down > 0) return `(${String(down)} down) Nexus3d`;
  if (degraded > 0) return `(${String(degraded)} degraded) Nexus3d`;
  return "Nexus3d";
}
