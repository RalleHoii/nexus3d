import type { Status } from "../api/client";
import { THEMES, type ThemeId } from "../theme/themes";

/** The scene's colours from the theme's tokens (ADR 0007/0018): the same as the DOM's. */
export function paletteOf(id: ThemeId) {
  const theme = THEMES[id];
  const t = theme.tokens;
  return {
    bg: t.bg,
    elev: t.elev,
    raised: t.raised,
    /** The ground of a zone. */
    plate: theme.light ? theme.scene.district : t.raised,
    fg: t.fg,
    faint: t.faint,
    ember: t.ember,
    steel: t.steel,
    status: {
      // Healthy glyphs stay neutral so that problems stand out; the label and
      // list still show the healthy icon.
      healthy: theme.light ? t.muted : "#cfd3cc",
      degraded: t.status.degraded,
      down: t.status.down,
      unknown: t.status.unknown,
      none: t.status.none,
      misconfigured: t.status.none,
    } satisfies Record<Status, string>,
  };
}

export type Palette = ReturnType<typeof paletteOf>;
