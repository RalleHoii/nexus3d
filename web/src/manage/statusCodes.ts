/** Which HTTP answers count as healthy: codes and classes, as `expect_status` holds them. */
export type Expect = (number | "1xx" | "2xx" | "3xx" | "4xx" | "5xx")[];
export type Mode = "default" | "2xx" | "custom";

const CLASS = /^[1-5]xx$/;

export function modeOf(value: Expect): Mode {
  if (value.length === 0) return "default";
  if (value.length === 1 && value[0] === "2xx") return "2xx";
  return "custom";
}

export function formatExpect(value: Expect): string {
  return value.join(", ");
}

/** "200, 204, 3xx" as codes and classes; an error names the first part that is neither. */
export function parseExpect(text: string): { value: Expect } | { error: string } {
  const value: Expect = [];
  for (const part of text.split(/[\s,]+/).filter(Boolean)) {
    const lower = part.toLowerCase();
    if (CLASS.test(lower)) {
      value.push(lower as Expect[number]);
    } else if (/^\d{3}$/.test(part) && Number(part) >= 100 && Number(part) <= 599) {
      value.push(Number(part));
    } else {
      return { error: `${part} is neither a status code (100 to 599) nor a class like 2xx` };
    }
  }
  if (value.length === 0) return { error: "Enter at least one code or class, e.g. 200, 204 or 2xx" };
  return { value: [...new Set(value)] };
}

