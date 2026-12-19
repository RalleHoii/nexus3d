import { describe, expect, it } from "vitest";


import { contrast, deltaE, parse, type Rgb, simulate } from "./color";
import { effectiveTheme, THEME_IDS, THEMES } from "./themes";

const STATUSES = ["healthy", "degraded", "down"] as const;

describe.each(THEME_IDS)("theme %s (ADR 0018)", (id) => {
  const t = THEMES[id].tokens;
  const surfaces: [string, Rgb][] = [
    ["bg", parse(t.bg)],
    ["raised", parse(t.raised)],
    ["elev", parse(t.elev)],
  ];

  it("keeps every text colour at WCAG AA (4.5:1) on every surface", () => {
    const texts: [string, string][] = [
      ["fg", t.fg],
      ["muted", t.muted],
      ["faint", t.faint],
      ["ember", t.ember],
      ["steel", t.steel],
      ["coral", t.coral],
      ...Object.entries(t.status).map(([s, c]) => [`status ${s}`, c] as [string, string]),
    ];
    const low = [];
    for (const [name, color] of texts) {
      for (const [surface, rgb] of surfaces) {
        const ratio = contrast(parse(color), rgb);
        if (ratio < 4.5) low.push(`${name} on ${surface}: ${ratio.toFixed(2)}`);
      }
    }
    expect(low).toEqual([]);
  });

  it("keeps button text on the accent readable, also on its hover shade", () => {
    expect(contrast(parse(t.bg), parse(t.ember))).toBeGreaterThanOrEqual(4.5);
    // hover:bg-ember/90 over the page
    const bg = parse(t.bg);
    const ember = parse(t.ember);
    const hover: Rgb = [0, 1, 2].map((i) => (ember[i] ?? 0) * 0.9 + (bg[i] ?? 0) * 0.1) as Rgb;
    expect(contrast(bg, hover)).toBeGreaterThanOrEqual(4.5);
  });

  it("shows keyboard focus at 3:1 or more (WCAG 2.4.7, 1.4.11)", () => {
    // The focus ring and a focused field's border are the accent: against every surface,
    // and against the resting border it replaces.
    const low = [];
    for (const [surface, rgb] of surfaces) {
      const ring = contrast(parse(t.ember), rgb);
      if (ring < 3) low.push(`ring on ${surface}: ${ring.toFixed(2)}`);
      const change = contrast(parse(t.ember), parse(t.line, rgb));
      if (change < 3) low.push(`border change on ${surface}: ${change.toFixed(2)}`);
    }
    expect(low).toEqual([]);
  });

  it("shows the edge of a form field at 3:1 or more on every surface (WCAG 1.4.11)", () => {
    const low = [];
    for (const [surface, rgb] of surfaces) {
      const ratio = contrast(parse(t.lineControl, rgb), rgb);
      if (ratio < 3) low.push(`field border on ${surface}: ${ratio.toFixed(2)}`);
      // A focused field adds an accent ring outside its border, on the surface itself.
      const ring = contrast(parse(t.ember), rgb);
      if (ring < 3) low.push(`field focus ring on ${surface}: ${ring.toFixed(2)}`);
    }
    expect(low).toEqual([]);
  });

  it("keeps status colours at 3:1 as graphics (dots, icons, bars) on every surface", () => {
    const low = [];
    for (const [status, color] of Object.entries(t.status)) {
      for (const [surface, rgb] of surfaces) {
        if (contrast(parse(color), rgb) < 3) low.push(`${status} on ${surface}`);
      }
    }
    expect(low).toEqual([]);
  });

  it("keeps lines visible but quiet", () => {
    const bg = parse(t.bg);
    expect(contrast(parse(t.lineStrong, bg), bg)).toBeGreaterThan(1.15);
  });

  it.skipIf(THEMES[id].scene.monochrome)(
    "keeps the status colours apart, also with red-green colour blindness",
    () => {
      const close = [];
      for (const vision of ["normal", "protanopia", "deuteranopia"] as const) {
        const shown = STATUSES.map((s): [string, Rgb] => {
          const rgb = parse(t.status[s]);
          return [s, vision === "normal" ? rgb : simulate(rgb, vision)];
        });
        for (const [i, [a, ca]] of shown.entries()) {
          for (const [b, cb] of shown.slice(i + 1)) {
            const d = deltaE(ca, cb);
            if (d < 20) close.push(`${vision}: ${a}/${b} ${d.toFixed(1)}`);
          }
        }
      }
      expect(close).toEqual([]);
    },
  );
});

describe("focus in the source", () => {
  it("never turns the focus ring off without another visible mark", () => {
    // A class that removes the outline must set the accent border or an inset bar on
    // focus; elements focused only by script (tabIndex -1) and the palette's single
    // field (its caret and the open dialog show where typing goes) are exempt.
    const files = import.meta.glob("../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true });
    const bare = [];
    for (const [file, text] of Object.entries(files)) {
      if (file.includes(".test.")) continue;
      const lines = text.split("\n");
      for (const [i, line] of lines.entries()) {
        if (!line.includes("focus:outline-none")) continue;
        // The element's attributes: this line and the few before it.
        const element = lines.slice(Math.max(0, i - 4), i + 1).join(" ");
        if (/focus:border-ember|focus:shadow-\[/.test(line) || element.includes("tabIndex={-1}")) continue;
        if (file.endsWith("CommandPalette.tsx") || (file.endsWith("Menu.tsx") && line.includes("pop-in"))) continue;
        bare.push(`${file}: ${line.trim().slice(0, 80)}`);
      }
    }
    expect(bare).toEqual([]);
  });
});

describe("themes", () => {
  it("keeps the load column apart from status, selection and arcs", () => {
    for (const theme of Object.values(THEMES)) {
      const others = [...Object.values(theme.tokens.status), theme.tokens.ember, theme.tokens.steel];
      const [normal, hot] = theme.scene.load;
      for (const color of theme.scene.monochrome ? [normal] : [normal, hot]) {
        for (const other of others) {
          expect(deltaE(parse(color), parse(other)), `${theme.id} ${color} vs ${other}`).toBeGreaterThanOrEqual(20);
        }
      }
      if (!theme.scene.monochrome) expect(deltaE(parse(normal), parse(hot))).toBeGreaterThanOrEqual(20);
    }
  });

  it("in Black and white tells status by shade too, not by hue", () => {
    const t = THEMES.mono.tokens;
    for (const color of Object.values(t.status)) {
      const [r, g, b] = parse(color);
      expect(Math.max(r, g, b) - Math.min(r, g, b)).toBeLessThan(0.01);
    }
  });

  it("chooses the account's theme, else the installation's, else Neon night", () => {
    expect(effectiveTheme("holo", "mono")).toBe("holo");
    expect(effectiveTheme(null, "mono")).toBe("mono");
    expect(effectiveTheme(null, null)).toBe("neon");
    expect(effectiveTheme("pink", undefined)).toBe("neon");
  });

});
