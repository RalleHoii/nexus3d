import type { components } from "../api/schema";

type Code = components["schemas"]["SyncErrorCode"];

/** What a failed read means and what to check (the server keeps the details in its log). */
const HINTS: Record<Code, string> = {
  unreachable: "no connection: check the address, the port and that it runs",
  timeout: "no answer in time: check that it is reachable from Nexus3d and not overloaded",
  auth: "refused: check the token or credentials and their rights",
  unsupported: "this version or kind is not supported",
  invalid_data: "it answered, but not as expected: check that the address points at the API itself",
  internal: "an error in Nexus3d: see its log",
  tls: "the secure connection was refused: paste the server's certificate authority (Proxmox: /etc/pve/pve-root-ca.pem) and use the name or address its certificate is for",
};

export function syncHint(code: Code): string {
  return HINTS[code];
}
