import type { ManualResource, ResourceType } from "../api/client";
import { RESOURCE_TYPES } from "../topology/vocabulary";

/** `name,type,zone,check` per line; check is empty, `tcp:host:port` or `http:URL`. */
export function parseCsv(text: string): { rows: ManualResource[]; errors: string[] } {
  const rows: ManualResource[] = [];
  const errors: string[] = [];
  text.split(/\r?\n/).forEach((line, i) => {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || /^name\s*,/i.test(trimmed)) return;
    const [name = "", type = "", zone = "", ...rest] = trimmed.split(",").map((p) => p.trim());
    const check = rest.join(",");
    const where = `line ${String(i + 1)}`;
    if (!name) {
      errors.push(`${where}: missing name`);
      return;
    }
    if (!RESOURCE_TYPES.includes(type as ResourceType)) {
      errors.push(`${where}: unknown type "${type}"`);
      return;
    }
    const row: ManualResource = { name, type: type as ResourceType, zone: zone || null };
    if (check.startsWith("tcp:")) {
      const [host = "", port = ""] = check.slice(4).split(":");
      if (!host || !/^\d+$/.test(port)) {
        errors.push(`${where}: write the TCP check as tcp:host:port`);
        return;
      }
      row.check = { kind: "tcp", host, port: Number(port) };
    } else if (check.startsWith("http:")) {
      row.check = { kind: "http", url: check.slice(5) };
    } else if (check) {
      errors.push(`${where}: write the check as tcp:host:port or http:URL`);
      return;
    }
    rows.push(row);
  });
  return { rows, errors };
}
