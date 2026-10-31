import type { Resource, Source } from "../api/client";
import { TYPE_LABEL } from "../topology/vocabulary";

/** What a Docker host can be: a node, VM or container (LXC) of another source that is
 * not itself Docker (ADR 0017 addendum). */
export interface Guest {
  /** `<source>/<external id>`, as stored in `runs_on`. */
  ref: string;
  name: string;
  label: string;
}

const HOSTS = new Set<Resource["type"]>(["host", "vm", "container"]);
const DOCKER = new Set(["docker", "agent"]);

export function guests(resources: readonly Resource[], sources: readonly Source[], self: string): Guest[] {
  const byId = new Map(sources.map((s) => [s.id, s]));
  const out: Guest[] = [];
  for (const r of resources) {
    const source = byId.get(r.source_id);
    if (!source || source.name === self || DOCKER.has(source.kind) || !HOSTS.has(r.type)) continue;
    const kind = r.type === "container" && source.kind === "proxmox" ? "LXC" : TYPE_LABEL[r.type];
    out.push({ ref: `${source.name}/${r.external_id}`, name: r.name, label: `${r.name} (${kind} · ${source.name})` });
  }
  return out.sort((a, b) => a.label.localeCompare(b.label));
}

/** A guest named like the host the Docker API reports for this source ("Is this
 * mgmt01?"): only a proposal, never applied without the person's yes. */
export function suggestedGuest(
  resources: readonly Resource[],
  sources: readonly Source[],
  self: string,
  candidates: readonly Guest[],
): Guest | null {
  const own = sources.find((s) => s.name === self);
  const host = own && resources.find((r) => r.source_id === own.id && r.type === "host");
  if (!host) return null;
  const name = host.name.trim().toLowerCase();
  const same = candidates.filter((g) => g.name.trim().toLowerCase() === name);
  return same.length === 1 ? (same[0] ?? null) : null;
}
