import { describe, expect, it } from "vitest";

import type { Relation } from "../api/client";
import { RESOURCE_TYPES } from "../topology/vocabulary";
import { RING_MAX } from "./Building";
import { dependents, LOT, SHAPE, stature } from "./layout";
import { partsOf, topOf } from "./looks";

describe("buildings (review of the city upgrade)", () => {
  it("stand taller the more depends on them, up to 2.2 times", () => {
    expect(stature(0)).toBe(1);
    expect(stature(1)).toBeCloseTo(1.4);
    expect(stature(3)).toBeGreaterThan(stature(1));
    expect(stature(1000)).toBe(2.2);
    const rel = (from: string, to: string, type: Relation["type"]) => ({ id: from + to, from_id: from, to_id: to, type, origin: "discovered" }) as Relation;
    const counts = dependents([rel("a", "db", "depends_on"), rel("b", "db", "runs_on"), rel("c", "net", "member_of"), rel("d", "d", "depends_on")]);
    expect(counts.get("db")).toBe(2);
    expect(counts.has("net")).toBe(false); // membership is no dependency
    expect(counts.has("d")).toBe(false);
  });

  it("carry their labels above every part, antennas and beacons included", () => {
    for (const type of RESOURCE_TYPES) {
      const { w, d, h } = SHAPE[type];
      const top = topOf(type, w, d, h * 2.2);
      for (const part of partsOf(type, w, d, h * 2.2)) {
        expect(top).toBeGreaterThanOrEqual(part.position[1]);
      }
    }
    const host = SHAPE.host;
    expect(topOf("host", host.w, host.d, host.h)).toBeGreaterThan(host.h * 1.9); // the antenna
  });

  it("keep their rings on their own lot, also when a ring pulses", () => {
    expect(RING_MAX + 0.38).toBeLessThan(LOT / 2); // the selection ring
    expect((RING_MAX + 0.14) * 1.12).toBeLessThan(LOT / 2); // a "down" ring at its widest
  });
});
