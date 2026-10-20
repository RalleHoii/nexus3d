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
export function matches(resource: Resource, filters: Filters): boolean {
  if (filters.types.size > 0 && !filters.types.has(resource.type)) return false;
  if (filters.statuses.size > 0 && !filters.statuses.has(resource.status)) return false;
  const query = filters.query.trim().toLowerCase();
  if (query === "") return true;
  return [resource.name, resource.external_id, resource.zone ?? ""].some((field) =>
    field.toLowerCase().includes(query),
  );
}

export function toggle<T>(set: ReadonlySet<T>, value: T): Set<T> {
  const next = new Set(set);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}
