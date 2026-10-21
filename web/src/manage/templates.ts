import type { ManualResource, ResourceType } from "../api/client";
import type { HandRelation } from "./relations";

/** A group of resources in a template, e.g. "the containers". */
export interface Role {
  id: string;
  label: string;
  type: ResourceType;
  /** Default number; `min` = `max` means it is fixed. */
  count: number;
  min: number;
  max: number;
  /** Name of the first one, then `<prefix>-2`, `<prefix>-3`… */
  prefix: string;
  /** Each one is related to the first resource of another role. */
  relation?: { type: HandRelation; to: string };
}

export interface Template {
  id: string;
  title: string;
  hint: string;
  roles: Role[];
}

/** A template is only a prefilled form for several resources (ADR 0017). */
export const TEMPLATES: Template[] = [
  {
    id: "docker",
    title: "Docker host with containers",
    hint: "A host and the containers that run on it",
    roles: [
      { id: "host", label: "Host", type: "host", count: 1, min: 1, max: 1, prefix: "docker-host" },
      {
        id: "containers",
        label: "Containers",
        type: "container",
        count: 3,
        min: 0,
        max: 30,
        prefix: "container",
        relation: { type: "runs_on", to: "host" },
      },
    ],
  },
  {
    id: "proxmox",
    title: "Proxmox with VMs",
    hint: "A hypervisor and its virtual machines",
    roles: [
      { id: "hypervisor", label: "Hypervisor", type: "host", count: 1, min: 1, max: 1, prefix: "proxmox" },
      {
        id: "vms",
        label: "VMs",
        type: "vm",
        count: 2,
        min: 0,
        max: 30,
        prefix: "vm",
        relation: { type: "runs_on", to: "hypervisor" },
      },
    ],
  },
  {
    id: "network",
    title: "Router, switches and access points",
    hint: "Switches on the router, access points on the first switch",
    roles: [
      { id: "router", label: "Router", type: "device", count: 1, min: 1, max: 1, prefix: "router" },
      {
        id: "switches",
        label: "Switches",
        type: "device",
        count: 1,
        min: 0,
        max: 20,
        prefix: "switch",
        relation: { type: "connects_to", to: "router" },
      },
      {
        id: "aps",
        label: "Access points",
        type: "device",
        count: 2,
        min: 0,
        max: 20,
        prefix: "ap",
        relation: { type: "connects_to", to: "switches" },
      },
    ],
  },
];

export interface Row {
  name: string;
  address: string;
}

/** A free name: `base`, else `base-2`, `base-3`… */
function free(base: string, taken: Set<string>): string {
  let name = base;
  for (let n = 2; taken.has(name); n += 1) name = `${base}-${String(n)}`;
  taken.add(name);
  return name;
}

/** Rows for `count` resources of a role, keeping what was typed in the first ones. */
export function rowsFor(role: Role, count: number, current: readonly Row[], taken: ReadonlySet<string>): Row[] {
  const used = new Set([...taken, ...current.map((r) => r.name)]);
  const rows = current.slice(0, count);
  while (rows.length < count) {
    const n = rows.length + 1;
    const base = role.max === 1 ? role.prefix : `${role.prefix}-${String(n)}`;
    rows.push({ name: free(base, used), address: "" });
  }
  return rows;
}

/**
 * The resources of a filled-in template: names as typed, each related to the first
 * resource of the role it points at (if that role has any). `check` turns an
 * address into a check (`null` for none).
 */
export function buildTemplate(
  template: Template,
  rows: Readonly<Record<string, readonly Row[]>>,
  zone: string | null,
  check: (address: string) => ManualResource["check"],
): ManualResource[] {
  const out: ManualResource[] = [];
  for (const role of template.roles) {
    const target = role.relation ? rows[role.relation.to]?.[0]?.name.trim() : undefined;
    for (const row of rows[role.id] ?? []) {
      const resource: ManualResource = {
        name: row.name.trim(),
        type: role.type,
        zone,
        check: check(row.address),
        depends_on: [],
        connects_to: [],
        member_of: [],
        runs_on: null,
        attributes: {},
      };
      if (role.relation && target) {
        if (role.relation.type === "runs_on") resource.runs_on = target;
        else resource[role.relation.type] = [target];
      }
      out.push(resource);
    }
  }
  return out;
}
