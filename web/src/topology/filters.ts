import type { Resource, ResourceType, Status } from "../api/client";

export interface Filters {
  types: ReadonlySet<ResourceType>;
  statuses: ReadonlySet<Status>;
  query: string;
}

export const NO_FILTERS: Filters = { types: new Set(), statuses: new Set(), query: "" };

export function isFiltering(filters: Filters): boolean {
  return filters.types.size > 0 || filters.statuses.size > 0 || filters.query.trim() !== "";
}

/** Empty sets mean "no restriction". */
/** ``host``: where it lives (names.tsx), so a host's name finds its containers and
 * networks too. */
export function matches(resource: Resource, filters: Filters, host: string | null = null): boolean {
  if (filters.types.size > 0 && !filters.types.has(resource.type)) return false;
  if (filters.statuses.size > 0 && !filters.statuses.has(resource.status)) return false;
  const query = filters.query.trim().toLowerCase();
  if (query === "") return true;
  return [...searchable(resource), ...(host ? [host] : [])].some((field) => field.toLowerCase().includes(query));
}

/** Attributes worth finding a resource by: where it is reached, what it runs. */
const FOUND_BY = ["url", "host", "address", "addresses", "subnet", "image", "mac", "node", "ip"];

/** Name, id, zone, tags and a few attributes ("where is 192.0.2.10?"). */
export function searchable(resource: Resource): string[] {
  const attributes = FOUND_BY.flatMap((key) => {
    const value = resource.attributes[key];
    return value === undefined ? [] : [String(value)];
  });
  return [resource.name, resource.external_id, resource.zone ?? "", ...(resource.tags ?? []), ...attributes];
}

export function toggle<T>(set: ReadonlySet<T>, value: T): Set<T> {
  const next = new Set(set);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}
