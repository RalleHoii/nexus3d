import { describe, expect, it } from "vitest";

import { localTime, timeAgo, timeOfDay } from "./time";

const now = new Date("2026-01-15T12:00:00Z");

describe("timeAgo", () => {
  it("formats past times relative to now", () => {
    expect(timeAgo("2026-01-15T11:59:48Z", now)).toBe("12 seconds ago");
    expect(timeAgo("2026-01-15T11:45:00Z", now)).toBe("15 minutes ago");
    expect(timeAgo("2026-01-14T12:00:00Z", now)).toBe("yesterday");
  });

  it("handles the present", () => {
    expect(timeAgo("2026-01-15T12:00:00Z", now)).toBe("now");
  });
});

describe("localTime", () => {
  it("formats with a time zone", () => {
    expect(localTime("2026-01-15T12:00:00Z")).toMatch(/2026/);
  });
});

describe("timeOfDay", () => {
  it("converts UTC to the given time zone", () => {
    expect(timeOfDay("2026-01-15T12:00:05Z", "Europe/Zurich")).toBe("13:00:05");
    expect(timeOfDay("2026-07-15T12:00:05Z", "Europe/Zurich")).toBe("14:00:05");
    expect(timeOfDay("2026-01-15T23:30:00Z", "Pacific/Auckland")).toBe("12:30:00");
  });
});
