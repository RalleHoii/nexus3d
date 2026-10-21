import type { ManualResource } from "../api/client";

type Attributes = NonNullable<ManualResource["attributes"]>;

export function attributesText(attributes: Attributes | undefined): string {
  return Object.entries(attributes ?? {})
    .map(([k, v]) => `${k}=${String(v)}`)
    .join("\n");
}

/** `key=value` lines; values that were not changed keep their type (number, boolean). */
export function parseAttributes(text: string, before: Attributes = {}): Attributes {
  const out: Attributes = {};
  for (const line of text.split(/\r?\n/)) {
    const at = line.indexOf("=");
    if (at <= 0) continue;
    const key = line.slice(0, at).trim();
    const value = line.slice(at + 1).trim();
    const old = before[key];
    out[key] = old !== undefined && String(old) === value ? old : value;
  }
  return out;
}
