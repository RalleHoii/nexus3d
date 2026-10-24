import { describe, expect, it } from "vitest";

import type { WhatIf } from "../api/client";
import { affectedText, type Draft, toDraft, toScenario } from "./rehearse";

function whatIf(names: string[], truncated = false): WhatIf {
  return {
    resource_id: "r0",
    name: "router",
    affected: names.map((name, n) => ({ id: `r${String(n + 1)}`, name, type: "service", zone: null, distance: names.length - n, via: null })),
    truncated,
  };
}

const draft: Draft = {
  key: 1,
  name: "db-chain",
  title: " Database chain ",
  description: "",
  minutes: "10",
  duration: 600,
  steps: [
    { key: 2, at: "120", resource: "demo/shop-api", status: "degraded", detail: "" },
    { key: 3, at: "0", resource: "demo/postgres", status: "down", detail: " disk full " },
  ],
};

describe("affectedText", () => {
  it("lists the nearest first and counts the rest", () => {
    expect(affectedText(whatIf(["far", "near"]))).toBe("near, far");
    expect(affectedText(whatIf(["a", "b", "c", "d", "e", "f", "g", "h"]))).toBe("h, g, f, e, d, c and 2 more");
  });

  it("does not claim a count when the server stopped counting", () => {
    expect(affectedText(whatIf(["a", "b"], true))).toBe("b, a and more");
  });
});

describe("toScenario", () => {
  it("keeps a stored duration that is no whole number of minutes", () => {
    // Review of 2e: 90 s came back as 120 s, and 89 s with a step at 89 blocked saving.
    const stored = toDraft({ name: "odd", title: "Odd", description: null, duration: 89, steps: [{ at: 89, resource: "demo/a", status: "down", detail: null }] });
    expect(stored.minutes).toBe("1");
    expect(toScenario(stored)).toMatchObject({ duration: 89 });
    expect(toScenario({ ...stored, minutes: "3" })).toMatchObject({ duration: 180 });
  });

  it("builds what the server takes: seconds, sorted steps, trimmed text", () => {
    expect(toScenario(draft)).toEqual({
      name: "db-chain",
      title: "Database chain",
      description: null,
      duration: 600,
      steps: [
        { at: 0, resource: "demo/postgres", status: "down", detail: "disk full" },
        { at: 120, resource: "demo/shop-api", status: "degraded", detail: null },
      ],
    });
  });

  it("says what is wrong before asking the server", () => {
    expect(toScenario({ ...draft, name: "DB Chain" })).toMatch(/lowercase letters/);
    expect(toScenario({ ...draft, title: "  " })).toMatch(/title/);
    expect(toScenario({ ...draft, minutes: "61" })).toMatch(/1 to 60 minutes/);
    expect(toScenario({ ...draft, minutes: "1" })).toMatch(/between 0 and 60 seconds/);
    expect(toScenario({ ...draft, steps: [] })).toMatch(/at least one step/);
    // A cleared field is no step at 0 seconds.
    expect(toScenario({ ...draft, steps: [{ key: 5, at: " ", resource: "demo/a", status: "down", detail: "" }] })).toMatch(
      /between 0 and 600 seconds/,
    );
    expect(toScenario({ ...draft, steps: [{ key: 4, at: "0", resource: "", status: "down", detail: "" }] })).toMatch(
      /names a resource/,
    );
  });
});
