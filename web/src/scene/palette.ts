import type { Status } from "../api/client";

/** Reads design tokens from CSS (ADR 0007) so the scene and the DOM use the same colours. */
function token(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback;
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

export function readPalette() {
  return {
    bg: token("--bg", "#0a0a0b"),
    elev: token("--bg-elev", "#19191c"),
    raised: token("--bg-raised", "#111113"),
    fg: token("--fg", "#f2f0eb"),
    faint: token("--fg-faint", "#84817b"),
    ember: token("--ember", "#ff6a3d"),
    steel: token("--steel", "#9fb4d8"),
    status: {
      // Healthy glyphs stay neutral so that problems stand out; the label and
      // list still show the green healthy icon.
      healthy: "#cfd3cc",
      degraded: token("--status-degraded", "#e8b24a"),
      down: token("--status-down", "#ff5468"),
      unknown: token("--status-unknown", "#84817b"),
    } satisfies Record<Status, string>,
  };
}

export type Palette = ReturnType<typeof readPalette>;
