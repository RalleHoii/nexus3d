import type { ManualResource, ResourceType } from "../api/client";
import { RESOURCE_TYPES } from "../topology/vocabulary";

type Check = NonNullable<ManualResource["check"]>;

const HEADER = /^name\s*,\s*type\s*,\s*zone\s*,\s*check\s*$/i;

/** `host:port`, `[IPv6]:port` or a bare IPv6 address with the port after the last colon. */
export function parseHostPort(text: string): { host: string; port: number } | null {
  const bracketed = /^\[([0-9a-f:.]+)\]:(\d{1,5})$/i.exec(text);
  const plain = /^([^\s:[\]]+):(\d{1,5})$/.exec(text);
  const bare = /^([0-9a-f]*:[0-9a-f:.]*:[0-9a-f:.]*):(\d{1,5})$/i.exec(text); // 2+ colons
  const match = bracketed ?? plain ?? bare;
  if (!match?.[1] || !match[2]) return null;
  const port = Number(match[2]);
  return port >= 1 && port <= 65535 ? { host: match[1], port } : null;
}

/** A check written as `tcp:host:port`, `http:URL` or just the URL. */
function parseCheck(text: string): Check | null | "invalid" {
  if (!text) return null;
  if (/^https?:\/\//i.test(text)) return { kind: "http", url: text };
  if (text.startsWith("http:")) {
    const url = text.slice(5);
    return /^https?:\/\//i.test(url) ? { kind: "http", url } : "invalid";
  }
  if (text.startsWith("tcp:")) {
    const target = parseHostPort(text.slice(4));
    return target ? { kind: "tcp", ...target } : "invalid";
  }
  return "invalid";
}

/**
 * `name,type,zone,check` per line; check is empty, `tcp:host:port`, `http:URL` or the
 * URL. Lines starting with `#` and a header line are skipped.
 */
export function parseCsv(text: string): { rows: ManualResource[]; errors: string[] } {
  const rows: ManualResource[] = [];
  const errors: string[] = [];
  const seen = new Set<string>();
  text.split(/\r?\n/).forEach((line, i) => {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || (i === 0 && HEADER.test(trimmed))) return;
    const [name = "", type = "", zone = "", ...rest] = trimmed.split(",").map((p) => p.trim());
    const where = `line ${String(i + 1)}`;
    if (!name) {
      errors.push(`${where}: missing name`);
      return;
    }
    if (seen.has(name)) {
      errors.push(`${where}: "${name}" appears twice`);
      return;
    }
    if (!RESOURCE_TYPES.includes(type as ResourceType)) {
      errors.push(`${where}: unknown type "${type}"`);
      return;
    }
    const check = parseCheck(rest.join(","));
    if (check === "invalid") {
      errors.push(`${where}: write the check as tcp:host:port or http:URL`);
      return;
    }
    seen.add(name);
    rows.push({ name, type: type as ResourceType, zone: zone || null, ...(check ? { check } : {}) });
  });
  return { rows, errors };
}
