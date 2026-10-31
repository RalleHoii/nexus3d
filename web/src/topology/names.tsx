import { createContext, useContext } from "react";

import type { Relation, Resource, Source } from "../api/client";

/**
 * Where a resource lives, to tell apart what has the same name: "hawser_default" exists
 * on every Docker host (homelab feedback). The host is what it runs on, else the one
 * host of its source, else the source's name.
 */
export interface Names {
  /** The host or source of a resource; null when it is a host itself. */
  hostOf: (id: string) => string | null;
  /** The name, with " · host" when the name alone is not unique. */
  shown: (resource: Resource) => string;
}

export function namesOf(resources: readonly Resource[], relations: readonly Relation[], sources: readonly Source[]): Names {
  const byId = new Map(resources.map((r) => [r.id, r]));
  const sourceName = new Map(sources.map((s) => [s.id, s.name]));
  const hostsOfSource = new Map<string, Resource[]>();
  for (const r of resources) {
    if (r.type !== "host") continue;
    hostsOfSource.set(r.source_id, [...(hostsOfSource.get(r.source_id) ?? []), r]);
  }
  const runsOn = new Map<string, string>();
  for (const rel of relations) {
    if (rel.type === "runs_on" && !runsOn.has(rel.from_id)) runsOn.set(rel.from_id, rel.to_id);
  }
  const host = new Map<string, string | null>();
  for (const r of resources) {
    const target = runsOn.get(r.id);
    const own = hostsOfSource.get(r.source_id) ?? [];
    if (target !== undefined && byId.has(target)) host.set(r.id, byId.get(target)?.name ?? null);
    else if (r.type === "host") host.set(r.id, null);
    else if (own.length === 1) host.set(r.id, own[0]?.name ?? null);
    else host.set(r.id, sourceName.get(r.source_id) ?? null);
  }
  const count = new Map<string, number>();
  for (const r of resources) count.set(r.name, (count.get(r.name) ?? 0) + 1);
  return {
    hostOf: (id) => host.get(id) ?? null,
    shown: (r) => {
      const where = host.get(r.id);
      return (count.get(r.name) ?? 0) > 1 && where ? `${r.name} · ${where}` : r.name;
    },
  };
}

const PLAIN: Names = { hostOf: () => null, shown: (r) => r.name };

export const NamesContext = createContext<Names>(PLAIN);

export function useNames(): Names {
  return useContext(NamesContext);
}
