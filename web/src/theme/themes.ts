import type { Status } from "../api/client";

/**
 * The four themes (ADR 0018): one set of tokens for the console and the scene. The
 * encoding is the same in every theme; only the looks change. Every theme passes the
 * same checks (themes.test.ts): text contrast WCAG AA, status colours apart also
 * with red-green colour blindness (Black and white: by shape alone).
 */
export const THEME_IDS = ["neon", "miniature", "holo", "mono"] as const;
export type ThemeId = (typeof THEME_IDS)[number];

export interface ThemeTokens {
  bg: string;
  raised: string;
  elev: string;
  fg: string;
  muted: string;
  faint: string;
  line: string;
  lineStrong: string;
  /** The resting border of form fields: 3:1 or more on every surface (WCAG 1.4.11). */
  lineControl: string;
  /** The interaction accent: the same role in every theme. */
  ember: string;
  coral: string;
  steel: string;
  status: Record<Status, string>;
}

export interface SceneLook {
  /** The ground around the districts. */
  ground: string;
  district: string;
  /** Buildings of healthy resources: their body and their lit windows or edges. */
  body: string;
  lit: string;
  /** Edges of every building. */
  edge: string;
  ambient: number;
  sun: number;
  /** Fog towards the horizon, as a share of the scene's size (0: none). */
  fog: number;
  /** See-through buildings (Holo blueprint). */
  glass: boolean;
  /** Healthy buildings are white and status shows by shade, hatching and rings only. */
  monochrome: boolean;
  /** The sky behind the city, from the top to the horizon. */
  sky: [string, string];
  /** Streets between the districts, and the sides of the district blocks. */
  street: string;
  side: string;
  /** How strongly lights glow (0: no glow); only with full effects. */
  bloom: number;
  /** How dark shadows fall (0 to 1). */
  shadow: number;
  /** The load column on buildings: in use, and from 85 % (apart from status, arcs and
   * selection); Black and white has one shade for both (its shades tell status). */
  load: [string, string];
}

export interface Theme {
  id: ThemeId;
  label: string;
  hint: string;
  light: boolean;
  tokens: ThemeTokens;
  scene: SceneLook;
}

export const THEMES: Record<ThemeId, Theme> = {
  neon: {
    id: "neon",
    label: "Neon night",
    hint: "Dark, lit windows, neon edges. The default.",
    light: false,
    tokens: {
      bg: "#0a0a0b",
      raised: "#111113",
      elev: "#19191c",
      fg: "#f2f0eb",
      muted: "#a19d96",
      faint: "#8a8781",
      line: "rgb(242 240 235 / 0.08)",
      lineStrong: "rgb(242 240 235 / 0.16)",
      lineControl: "#6e6b66",
      ember: "#ff6a3d",
      coral: "#f0997b",
      steel: "#9fb4d8",
      status: { healthy: "#5ccf9a", degraded: "#e8b24a", down: "#ff5468", unknown: "#8a8781", none: "#8a8781", misconfigured: "#8a8781" },
    },
    scene: {
      ground: "#07070a",
      district: "#181b2b",
      body: "#151827",
      lit: "#ffd59a",
      edge: "#8f9dff",
      ambient: 0.35,
      sun: 0.6,
      fog: 1.6,
      glass: false,
      monochrome: false,
      sky: ["#030308", "#171332"],
      street: "#0c0c14",
      side: "#08080e",
      bloom: 1.1,
      shadow: 0.65,
      load: ["#a78bfa", "#f0997b"],
    },
  },
  miniature: {
    id: "miniature",
    label: "Miniature",
    hint: "A light architectural model in daylight.",
    light: true,
    tokens: {
      bg: "#f3efe6",
      raised: "#fbf8f2",
      elev: "#e9e3d6",
      fg: "#1f1c17",
      muted: "#514b42",
      faint: "#5f594f",
      line: "rgb(31 28 23 / 0.10)",
      lineStrong: "rgb(31 28 23 / 0.20)",
      lineControl: "#857d70",
      ember: "#a5380c",
      coral: "#9c4a2f",
      steel: "#3f5f8a",
      status: { healthy: "#17663f", degraded: "#855600", down: "#9e1f7a", unknown: "#5f594f", none: "#5f594f", misconfigured: "#5f594f" },
    },
    scene: {
      ground: "#d9cfbb",
      district: "#e6dfcf",
      body: "#fcf9f2",
      lit: "#fcf9f2",
      edge: "#6f6352",
      ambient: 0.45,
      sun: 1.9,
      fog: 2.2,
      glass: false,
      monochrome: false,
      sky: ["#f7f1e4", "#e2d5bb"],
      street: "#ece3cf",
      side: "#c2b59a",
      bloom: 0,
      shadow: 0.4,
      load: ["#6b4fa0", "#c026d3"],
    },
  },
  holo: {
    id: "holo",
    label: "Holo blueprint",
    hint: "See-through volumes with glowing edges over a grid.",
    light: false,
    tokens: {
      bg: "#04121a",
      raised: "#071c27",
      elev: "#0c2635",
      fg: "#e3f6ff",
      muted: "#9cc4d4",
      faint: "#7aa7ba",
      line: "rgb(120 210 255 / 0.10)",
      lineStrong: "rgb(120 210 255 / 0.22)",
      lineControl: "#3f7891",
      ember: "#ff7a45",
      coral: "#ffa184",
      steel: "#5fd4ff",
      status: { healthy: "#5ccf9a", degraded: "#e8b24a", down: "#ff5468", unknown: "#7aa7ba", none: "#7aa7ba", misconfigured: "#7aa7ba" },
    },
    scene: {
      ground: "#03101a",
      district: "#06202c",
      body: "#0e3a4f",
      lit: "#7fe3ff",
      edge: "#5fd4ff",
      ambient: 0.5,
      sun: 0.4,
      fog: 1.8,
      glass: true,
      monochrome: false,
      sky: ["#01070d", "#07283b"],
      street: "#04131c",
      side: "#020c13",
      bloom: 0.9,
      shadow: 0.3,
      load: ["#c9a7ff", "#fde68a"],
    },
  },
  mono: {
    id: "mono",
    label: "Black and white",
    hint: "A paper model: status without colour. Also for printing and colour blindness.",
    light: true,
    tokens: {
      bg: "#ffffff",
      raised: "#fafafa",
      elev: "#efefef",
      fg: "#0d0d0d",
      muted: "#3d3d3d",
      faint: "#575757",
      line: "rgb(0 0 0 / 0.12)",
      lineStrong: "rgb(0 0 0 / 0.28)",
      lineControl: "#858585",
      ember: "#b23d0e",
      coral: "#8a3a24",
      steel: "#3d3d3d",
      status: { healthy: "#1f1f1f", degraded: "#4a4a4a", down: "#000000", unknown: "#575757", none: "#575757", misconfigured: "#575757" },
    },
    scene: {
      ground: "#f4f4f4",
      district: "#ffffff",
      body: "#ffffff",
      lit: "#ffffff",
      edge: "#1a1a1a",
      ambient: 0.5,
      sun: 1.8,
      fog: 0,
      glass: false,
      monochrome: true,
      sky: ["#ffffff", "#ececec"],
      street: "#f7f7f7",
      side: "#d2d2d2",
      bloom: 0,
      shadow: 0.3,
      load: ["#9a9a9a", "#9a9a9a"],
    },
  },
};

/** What applies: the account's choice, else the installation's, else Neon night (the
 * maintainer's decision of 2026-10-21; a light system preference is only suggested). */
export function effectiveTheme(
  own: string | null | undefined,
  installation: string | null | undefined,
): ThemeId {
  const known = (value: string | null | undefined): value is ThemeId =>
    (THEME_IDS as readonly string[]).includes(value ?? "");
  if (known(own)) return own;
  if (known(installation)) return installation;
  return "neon";
}

const VARS: Record<Exclude<keyof ThemeTokens, "status">, string> = {
  bg: "--bg",
  raised: "--bg-raised",
  elev: "--bg-elev",
  fg: "--fg",
  muted: "--fg-muted",
  faint: "--fg-faint",
  line: "--line",
  lineStrong: "--line-strong",
  lineControl: "--line-control",
  ember: "--ember",
  coral: "--coral",
  steel: "--steel",
};

/** The theme's tokens on the page: every component and the scene read them. */
export function applyTheme(id: ThemeId, root: HTMLElement = document.documentElement): void {
  const theme = THEMES[id];
  for (const [key, name] of Object.entries(VARS)) {
    root.style.setProperty(name, theme.tokens[key as keyof typeof VARS]);
  }
  for (const [status, color] of Object.entries(theme.tokens.status)) {
    root.style.setProperty(`--status-${status}`, color);
  }
  root.style.colorScheme = theme.light ? "light" : "dark";
  root.dataset.theme = id;
}
