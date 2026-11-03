import { describe, expect, it } from "vitest";

import type { Resource } from "../api/client";
import { field, resourcesCsv } from "./csv";

const r: Resource = {
  id: "1", source_id: "s1", external_id: "x", type: "service", name: "=HYPERLINK(\"http://evil.example\")",
  zone: "home", attributes: { url: "https://nas.example.org" }, status: "down", stale: false, simulated: false,
  flapping: false, unconfirmed: false, last_seen_at: "", failing_since: "2026-01-15T12:00:00Z", tags: ["nas", "backup"],
};

describe("CSV export", () => {
  it("neutralises formulas and quotes what needs it", () => {
    expect(field("=1+1")).toBe("'=1+1");
    expect(field("-2")).toBe("'-2");
    expect(field("@SUM(A1)")).toBe("'@SUM(A1)");
    expect(field("a,b")).toBe('"a,b"');
    expect(field('say "hi"')).toBe('"say ""hi"""');
    expect(field("plain")).toBe("plain");
    // Review: after spaces or quotes, full width, or a line break first.
    expect(field(" =1+1")).toBe("' =1+1");
    expect(field("\"=1")).toBe('"\'""=1"');
    expect(field("\uFF1D1+1")).toBe("'\uFF1D1+1");
    expect(field("\nx")).toBe("\"'\nx\"");
    expect(field("a-b")).toBe("a-b");
  });

  it("writes one line per resource", () => {
    const text = resourcesCsv([r], () => "inventory");
    expect(text.startsWith("\uFEFF")).toBe(true); // UTF-8 for spreadsheet programs
    const [header, line] = text.slice(1).split("\r\n");
    expect(header).toBe("name,type,status,failing_since,zone,source,tags,address");
    expect(line).toBe(`"'=HYPERLINK(""http://evil.example"")",service,down,2026-01-15T12:00:00Z,home,inventory,nas backup,https://nas.example.org`);
  });
});
