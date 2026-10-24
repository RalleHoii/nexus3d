import type { Resource, Source } from "../api/client";

/** A resource the console can change, and how to address it in the API. */
export type Handle =
  | { kind: "manual"; source: string; name: string }
  | { kind: "website"; source: string; name: string };

export type Managed = { handle: Handle; reason: null } | { handle: null; reason: string };

const SITE = "site:";

export function locked(reason: string): Managed {
  return { handle: null, reason };
}

/**
 * Whether and how the console can change `resource`. Everything else says why not,
 * so menus can show the reason instead of hiding the action.
 */
/** A device an agent found around its host (ADR 0027): it can be excluded. */
export function discovered(resource: Resource): boolean {
  return resource.type === "device" && resource.external_id.startsWith("device:") && "discovered" in resource.attributes;
}

export function managedOf(resource: Resource, source: Source | undefined): Managed {
  if (!source) return locked("Its source is not known yet.");
  if (source.managed_by === "file") return locked("Declared in nexus.yaml: change it there.");
  if (source.managed_by === "server") {
    return locked(
      source.kind === "mock"
        ? "Part of the demo: switch the demo off in Settings."
        : "Set by the server's configuration.",
    );
  }
  if (source.kind === "manual") {
    return { handle: { kind: "manual", source: source.name, name: resource.external_id }, reason: null };
  }
  if (source.kind === "probe") {
    if (resource.external_id.startsWith(SITE)) {
      const name = resource.external_id.slice(SITE.length);
      return { handle: { kind: "website", source: source.name, name }, reason: null };
    }
    return locked("Follows from a website: change or delete the website.");
  }
  if (source.kind === "docker" && discovered(resource)) {
    return locked(`Found on the network by the agent on ${source.name}: exclude it to hide it.`);
  }
  if (source.kind === "docker") {
    return locked(`Discovered by Docker (${source.name}): remove the host in Settings to drop it.`);
  }
  if (source.kind === "proxmox") {
    return locked(`Read from Proxmox (${source.name}): change it there, or remove the host in Settings.`);
  }
  return locked(`Discovered by ${source.name}.`);
}

export const READ_ONLY = "Viewers only look: ask an administrator for the operator role to change things.";

/** `<source>/<external id>`: how a hand-made resource refers to any other. */
export function reference(resource: Resource, source: Source | undefined): string | null {
  return source ? `${source.name}/${resource.external_id}` : null;
}
