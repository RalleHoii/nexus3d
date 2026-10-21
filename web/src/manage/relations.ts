import type { ManualResource, RelationType, Resource, ResourceType, Source } from "../api/client";

/** Relations a resource declared by hand can have (ADR 0017). */
export const HAND_RELATIONS = ["depends_on", "runs_on", "connects_to", "member_of"] as const;
export type HandRelation = (typeof HAND_RELATIONS)[number];

export const RELATION_LABEL: Record<HandRelation, { label: string; hint: string }> = {
  runs_on: { label: "Runs on", hint: "A container on its host, a VM on its hypervisor" },
  connects_to: { label: "Connected to", hint: "Plugged into a switch, router or access point" },
  member_of: { label: "Member of", hint: "Part of a network; its failure is not passed on" },
  depends_on: { label: "Depends on", hint: "Fails when the other one fails" },
};

/** The field of `ManualResource` that holds each relation. */
export const RELATION_FIELD = {
  depends_on: "depends_on",
  runs_on: "runs_on",
  connects_to: "connects_to",
  member_of: "member_of",
} as const satisfies Record<HandRelation, keyof ManualResource>;

const WORKLOADS = new Set<ResourceType>(["container", "service", "database", "proxy", "website", "vm"]);
const HOSTS = new Set<ResourceType>(["host", "vm"]);
const WIRED = new Set<ResourceType>(["device", "host", "vm", "network"]);

/** The type that fits two resources best, preselected when connecting them. */
export function suggestRelation(from: ResourceType, to: ResourceType): HandRelation {
  if (to === "network" && from !== "network") return "member_of";
  if (HOSTS.has(to) && WORKLOADS.has(from) && !(from === "vm" && to === "vm")) return "runs_on";
  if (to === "device" && WIRED.has(from)) return "connects_to";
  return "depends_on";
}

export function isHandRelation(type: RelationType): type is HandRelation {
  return (HAND_RELATIONS as readonly string[]).includes(type);
}

/** All references of a hand resource, per relation type. */
export function refsOf(r: ManualResource): Record<HandRelation, string[]> {
  return {
    depends_on: r.depends_on ?? [],
    runs_on: r.runs_on ? [r.runs_on] : [],
    connects_to: r.connects_to ?? [],
    member_of: r.member_of ?? [],
  };
}

/** Where `resource` lives, as the API's relation endpoints want it. */
export function targetOf(resource: Resource, sourceById: ReadonlyMap<string, Source>) {
  const source = sourceById.get(resource.source_id);
  return source ? { to_source: source.name, to_id: resource.external_id } : null;
}

/** `r` with every reference passed through `fn`; `null` drops it. */
export function mapRefs(r: ManualResource, fn: (ref: string, type: HandRelation) => string | null): ManualResource {
  const many = (type: HandRelation, refs: string[] | undefined) =>
    (refs ?? []).map((ref) => fn(ref, type)).filter((ref): ref is string => ref !== null);
  return {
    ...r,
    depends_on: many("depends_on", r.depends_on),
    runs_on: r.runs_on ? fn(r.runs_on, "runs_on") : null,
    connects_to: many("connects_to", r.connects_to),
    member_of: many("member_of", r.member_of),
  };
}
