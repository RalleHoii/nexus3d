import type { Load } from "../api/client";

/** The share of what it may use, 0 to 1 (one core when its cores are not known). */
export function cpuShare(load: Pick<Load, "cpu" | "cpus">): number | null {
  if (load.cpu === null) return null;
  return Math.min(1, Math.max(0, load.cpu / (load.cpus ?? 1)));
}

const UNITS = ["B", "KB", "MB", "GB", "TB"];

export function bytes(n: number): string {
  let value = n;
  let unit = 0;
  while (value >= 1024 && unit < UNITS.length - 1) {
    value /= 1024;
    unit++;
  }
  return `${value >= 10 || unit === 0 ? String(Math.round(value)) : value.toFixed(1)} ${UNITS[unit] ?? "B"}`;
}

/** "CPU 0.42 of 2 cores", "memory 310 MB of 2 GB (15 %)": what the source measured. */
export function loadParts(load: Load): string[] {
  const parts: string[] = [];
  if (load.cpu !== null) {
    const cores = load.cpu.toFixed(load.cpu < 10 ? 2 : 1);
    parts.push(
      load.cpus === null
        ? `CPU ${cores} cores`
        : `CPU ${cores} of ${String(load.cpus)} ${load.cpus === 1 ? "core" : "cores"}`,
    );
  }
  if (load.memory !== null) {
    parts.push(
      load.memory_limit === null
        ? `memory ${bytes(load.memory)}`
        : `memory ${bytes(load.memory)} of ${bytes(load.memory_limit)} (${String(Math.round((load.memory / load.memory_limit) * 100))} %)`,
    );
  }
  return parts;
}
