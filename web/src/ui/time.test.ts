import { describe, expect, it } from "vitest";

import { localTime, timeAgo } from "./time";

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
