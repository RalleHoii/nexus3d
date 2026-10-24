import { describe, expect, it } from "vitest";

import type { Load } from "../api/client";
import { bytes, cpuShare, loadParts } from "./load";

const base: Load = { resource_id: "r1", at: "2026-01-15T12:00:00Z", cpu: 0.5, cpus: 2, memory: 310 * 1024 ** 2, memory_limit: 2 * 1024 ** 3 };

describe("load", () => {
  it("shares the CPU by the cores it may use, capped", () => {
    expect(cpuShare(base)).toBe(0.25);
    expect(cpuShare({ cpu: 3, cpus: null })).toBe(1);
    expect(cpuShare({ cpu: null, cpus: 4 })).toBeNull();
  });

  it("says what was measured, and nothing that was not", () => {
    expect(loadParts(base)).toEqual(["CPU 0.50 of 2 cores", "memory 310 MiB of 2.0 GiB (15 %)"]);
    expect(loadParts({ ...base, cpu: null, memory_limit: null })).toEqual(["memory 310 MiB"]);
    expect(loadParts({ ...base, cpus: 1, memory: null })).toEqual(["CPU 0.50 of 1 core"]);
    expect(loadParts({ ...base, cpu: null, memory: null })).toEqual([]);
    expect(bytes(512)).toBe("512 B");
    expect(bytes(1536)).toBe("1.5 KiB");
    // Review of the load: 1048575 bytes read "1024 KB".
    expect(bytes(1048575)).toBe("1.0 MiB");
    expect(bytes(10 * 1024 - 1)).toBe("10 KiB");
  });
});
