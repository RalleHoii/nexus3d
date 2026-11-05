import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChunkBoundary } from "./ChunkBoundary";
import { NewVersionError, reloadOnce } from "./chunks";

function memory(): Pick<Storage, "getItem" | "setItem"> {
  const values = new Map<string, string>();
  return { getItem: (k) => values.get(k) ?? null, setItem: (k, v) => void values.set(k, v) };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("a chunk that is gone after an update (finding 3 of 2026-11-05)", () => {
  it("reloads the page once, not in a loop", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-05T10:00:00Z"));
    const storage = memory();
    const reload = vi.fn();
    expect(reloadOnce(storage, reload)).toBe(true);
    expect(reloadOnce(storage, reload)).toBe(false); // gone for real: no second reload
    expect(reload).toHaveBeenCalledTimes(1);
    vi.setSystemTime(new Date("2026-11-05T10:02:00Z")); // a later update: once more
    expect(reloadOnce(storage, reload)).toBe(true);
    expect(reloadOnce(null, reload)).toBe(false); // no storage: never reload blindly
  });

  it("says a new version is there instead of a black view", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    function Gone(): never {
      throw new NewVersionError();
    }
    render(
      <ChunkBoundary>
        <Gone />
      </ChunkBoundary>,
    );
    expect(screen.getByRole("alert").textContent).toContain("A new version of Nexus3d is available.");
    expect(screen.getByRole("button", { name: "Reload" })).toBeDefined();
  });
});
