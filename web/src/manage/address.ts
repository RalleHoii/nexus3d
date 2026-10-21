import type { ManualResource } from "../api/client";
import { parseHostPort } from "../settings/csv";

export type Check = NonNullable<ManualResource["check"]>;

/**
 * One field for the check: a URL is checked by HTTP (status line only), `host:port`
 * by connecting to the port; empty means no check (status unknown).
 */
export function parseAddress(text: string): { check: Check | null } | { error: string } {
  const value = text.trim();
  if (!value) return { check: null };
  if (/^https?:\/\//i.test(value)) return { check: { kind: "http", url: value } };
  const target = parseHostPort(value);
  if (target) return { check: { kind: "tcp", ...target } };
  return { error: "Write a URL (https://nas.example/) or host:port (192.0.2.10:22)." };
}

export function addressOf(check: Check | null | undefined): string {
  if (!check) return "";
  if (check.kind === "http") return check.url;
  return check.host.includes(":") ? `[${check.host}]:${String(check.port)}` : `${check.host}:${String(check.port)}`;
}

export function describeCheck(check: Check | null): string {
  if (!check) return "No check: the status stays unknown.";
  if (check.kind === "http") return "Checked by HTTP GET: only the status line is read.";
  return `Checked by connecting to port ${String(check.port)}; nothing is sent.`;
}
