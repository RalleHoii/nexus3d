import type { Relation, Resource } from "../api/client";

/**
 * What runs on what (homelab test 2026-11-03): a Proxmox node, its guests (LXC, VM), the
 * containers on a guest's Docker host, grouped by Compose project. Built from the
 * `runs_on` relations alone, so it is the same tree in the city, the topology and the
 * list. Pure and deterministic.
 */
export interface Hierarchy {
  /** Resource id -> what it runs on (a present resource), if anything. */
  parent: ReadonlyMap<string, string>;
  /** Resource id -> what runs on it, sorted by name. */
  children: ReadonlyMap<string, readonly string[]>;
  /** The top of a resource's chain: itself when it runs on nothing. */
  root: (id: string) => string;
  /** How far down the chain: 0 for a root. */
  depth: (id: string) => number;
}

/** The Compose project of a container, if it has one. */
export function composeProject(r: Resource): string | null {
  const project = r.attributes.project;
  return typeof project === "string" && project ? project : null;
}

function byName(byId: ReadonlyMap<string, Resource>) {
  return (a: string, b: string) => {
    const ra = byId.get(a);
    const rb = byId.get(b);
    return (ra?.name ?? "").localeCompare(rb?.name ?? "") || a.localeCompare(b);
  };
}

export function hierarchy(resources: readonly Resource[], relations: readonly Relation[]): Hierarchy {
  const byId = new Map(resources.map((r) => [r.id, r]));
  const parent = new Map<string, string>();
  // One parent each: the first by id, so a resource with two hosts stays put.
  const runsOn = relations
    .filter((r) => r.type === "runs_on" && r.from_id !== r.to_id && byId.has(r.from_id) && byId.has(r.to_id))
    .sort((a, b) => a.id.localeCompare(b.id));
  for (const r of runsOn) if (!parent.has(r.from_id)) parent.set(r.from_id, r.to_id);
  // A cycle (a runs on b runs on a) is broken where it closes.
  for (const id of [...parent.keys()].sort()) {
    const seen = new Set([id]);
    let at = parent.get(id);
    while (at !== undefined) {
      if (seen.has(at)) {
        parent.delete(id);
        break;
      }
      seen.add(at);
      at = parent.get(at);
    }
  }
  const children = new Map<string, string[]>();
  for (const [child, of] of parent) {
    const list = children.get(of);
    if (list) list.push(child);
    else children.set(of, [child]);
  }
  const order = byName(byId);
  for (const list of children.values()) list.sort(order);
  const roots = new Map<string, string>();
  const depths = new Map<string, number>();
  const walk = (id: string): [string, number] => {
    const known = roots.get(id);
    if (known !== undefined) return [known, depths.get(id) ?? 0];
    const up = parent.get(id);
    const [root, depth] = up === undefined ? [id, -1] : walk(up);
    roots.set(id, root);
    depths.set(id, depth + 1);
    return [root, depth + 1];
  };
  return {
    parent,
    children,
    root: (id) => walk(id)[0],
    depth: (id) => walk(id)[1],
  };
}

/** The ids from the root down to the resource. */
export function chain(tree: Hierarchy, id: string): string[] {
  const out = [id];
  for (let at = tree.parent.get(id); at !== undefined; at = tree.parent.get(at)) out.unshift(at);
  return out;
}
