import type { Resource } from "../api/client";

// A formula character, also after spaces or quotes and in its full-width form, or a
// control character a spreadsheet may act on.
const FORMULA = /^(?:[\s"']*[=+\-@\uFF1D\uFF0B\uFF0D\uFF20]|[\t\r\n])/;

/** One CSV field. Names come from the infrastructure: a leading = + - @ (or a tab or
 * carriage return) would run as a formula in a spreadsheet, so such a value gets a
 * leading apostrophe (OWASP, CSV injection). */
export function field(value: string): string {
  const safe = FORMULA.test(value) ? `'${value}` : value;
  return /[",\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

const ADDRESS_KEYS = ["url", "host", "address", "ip"] as const;

function address(r: Resource): string {
  for (const key of ADDRESS_KEYS) {
    const value = r.attributes[key];
    if (typeof value === "string" || typeof value === "number") return String(value);
  }
  return "";
}

/** The rows as shown, for a spreadsheet. */
export function resourcesCsv(rows: readonly Resource[], sourceName: (r: Resource) => string): string {
  const header = ["name", "type", "status", "failing_since", "zone", "source", "tags", "address"];
  const lines = rows.map((r) =>
    [
      r.name,
      r.type,
      r.status,
      r.failing_since ?? "",
      r.zone ?? "",
      sourceName(r),
      (r.tags ?? []).join(" "),
      address(r),
    ]
      .map(field)
      .join(","),
  );
  // The byte order mark tells spreadsheet programs the file is UTF-8.
  return `\uFEFF${[header.join(","), ...lines].join("\r\n")}\r\n`;
}
