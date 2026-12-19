import type { Resource, Status } from "../api/client";
import { TYPE_LABEL } from "../topology/vocabulary";

const SEVERITY: Record<Status, number> = { down: 0, degraded: 1, unknown: 2, misconfigured: 3, healthy: 4, none: 5 };

export type SortKey = "status" | "name" | "type" | "zone" | "source" | "tags";

/** Sorted copy; ties fall back to the name, so the order is stable. */
export function sortResources(
  resources: readonly Resource[],
  key: SortKey,
  ascending: boolean,
  sourceName: (r: Resource) => string,
): Resource[] {
  const text = (r: Resource): string =>
    key === "name"
      ? r.name
      : key === "type"
        ? TYPE_LABEL[r.type]
        : key === "zone"
          ? (r.zone ?? "￿")
          : key === "source"
            ? sourceName(r)
            : (r.tags ?? []).join(" ") || "￿";
  const compare = (a: Resource, b: Resource) =>
    key === "status"
      ? SEVERITY[a.status] - SEVERITY[b.status]
      : text(a).localeCompare(text(b), undefined, { numeric: true, sensitivity: "base" });
  const sorted = [...resources].sort((a, b) => compare(a, b) || a.name.localeCompare(b.name));
  return ascending ? sorted : sorted.reverse();
}

