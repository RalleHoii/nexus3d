import { describe, expect, it } from "vitest";

import type { Resource } from "../api/client";
import { matches, NO_FILTERS, toggle } from "./filters";

const db: Resource = {
  id: "1",
  source_id: "s",
  external_id: "postgres",
  type: "database",
  name: "postgres",
  zone: "homeserver",
  attributes: {},
  status: "degraded",
  stale: false,
  simulated: false,
  flapping: false,
  last_seen_at: "2026-01-01T00:00:00Z",
};

describe("matches", () => {
  it("matches everything without filters", () => {
    expect(matches(db, NO_FILTERS)).toBe(true);
  });

  it("filters by type and status", () => {
    expect(matches(db, { ...NO_FILTERS, types: new Set(["host"]) })).toBe(false);
    expect(matches(db, { ...NO_FILTERS, statuses: new Set(["degraded", "down"]) })).toBe(true);
  });

  it("searches name, id and zone case-insensitively", () => {
    expect(matches(db, { ...NO_FILTERS, query: "HOME" })).toBe(true);
    expect(matches(db, { ...NO_FILTERS, query: "redis" })).toBe(false);
  });
});

describe("toggle", () => {
  it("adds and removes without mutating", () => {
    const empty = new Set<string>();
    const one = toggle(empty, "a");
    expect([...one]).toEqual(["a"]);
    expect(empty.size).toBe(0);
    expect(toggle(one, "a").size).toBe(0);
  });
});
