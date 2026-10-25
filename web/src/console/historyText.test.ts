import { describe, expect, it } from "vitest";

import type { History } from "../api/client";
import { downTime, duration, failingFor, failingSinceText, percent } from "./historyText";

describe("history texts", () => {
  it("rounds availability without claiming 100 % too early", () => {
    expect(percent(null)).toBe("–");
    expect(percent(1)).toBe("100 %");
    expect(percent(0.9994)).toBe("99.94 %");
    // Review of ADR 0030: 17 minutes down in 30 days read "100 %".
    expect(percent(0.9996)).toBe("99.96 %");
    expect(percent(0.99999)).toBe("99.99 %");
    expect(percent(0.987)).toBe("98.7 %");
    expect(percent(0)).toBe("0 %");
    // Binary fractions: 0.29 * 1000 is 289.99999999999994, which read "28.9 %".
    expect(percent(0.29)).toBe("29.0 %");
    expect(percent(0.57)).toBe("57.0 %");
  });

  it("says durations in words and counts only real time down", () => {
    expect(duration(40)).toBe("40 s");
    expect(duration(3900)).toBe("1 h 5 min");
    expect(duration(7200)).toBe("2 h");
    const history = {
      resource_id: "r",
      availability: { day: null, week: null, month: null },
      load: [],
      day: [
        { start: "2026-01-15T10:00:00Z", end: "2026-01-15T10:30:00Z", status: "down", simulated: false },
        { start: "2026-01-15T10:30:00Z", end: "2026-01-15T11:30:00Z", status: "down", simulated: true },
        { start: "2026-01-15T11:30:00Z", end: "2026-01-15T12:00:00Z", status: "healthy", simulated: false },
      ],
    } satisfies History;
    expect(downTime(history)).toBe(1800);
  });
});

describe("failing for", () => {
  it("says how long, only while failing", () => {
    const now = new Date("2026-01-15T12:12:00Z");
    expect(failingFor("down", "2026-01-15T12:00:00Z", now)).toBe("down 12 min");
    expect(failingFor("degraded", "2026-01-15T10:00:00Z", now)).toBe("degraded 2 h 12 min");
    expect(failingFor("healthy", "2026-01-15T12:00:00Z", now)).toBeNull();
    expect(failingFor("down", null, now)).toBeNull();
  });
});

describe("failing since", () => {
  it("adds the date once the failure is not from the last hours", () => {
    const now = new Date("2026-01-15T12:12:00Z");
    expect(failingSinceText("2026-01-15T12:00:00Z", now, "UTC")).toBe("since 12:00:00 (12 min)");
    const old = failingSinceText("2026-01-14T09:00:00Z", now, "UTC");
    expect(old).toMatch(/^since .*14.* 09:00:00 \(27 h 12 min\)$/);
    expect(old).toMatch(/Jan/);
  });
});
