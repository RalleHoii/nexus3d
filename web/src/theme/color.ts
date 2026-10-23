/** Colour arithmetic for the theme checks: WCAG contrast and colour-vision simulation. */

export type Rgb = [number, number, number];

/** `#rrggbb` or `rgb(r g b / a)` over a background, as 0–1 channels. */
export function parse(color: string, over: Rgb = [0, 0, 0]): Rgb {
  const hex = /^#([0-9a-f]{6})$/i.exec(color)?.[1];
  if (hex) {
    const n = Number.parseInt(hex, 16);
    return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
  }
  const rgb = /^rgb\((\d+) (\d+) (\d+)(?: \/ ([\d.]+))?\)$/.exec(color);
  if (!rgb) throw new Error(`not a colour: ${color}`);
  const a = rgb[4] === undefined ? 1 : Number(rgb[4]);
  const [, r, g, b] = rgb;
  const mix = (value: string | undefined, under: number) => (Number(value) / 255) * a + under * (1 - a);
  return [mix(r, over[0]), mix(g, over[1]), mix(b, over[2])];
}

function linear(c: number): number {
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function luminance([r, g, b]: Rgb): number {
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
}

/** WCAG 2 contrast ratio, 1 to 21. */
export function contrast(a: Rgb, b: Rgb): number {
  const [la, lb] = [luminance(a), luminance(b)];
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** Machado et al. (2009), severity 1, applied in linear RGB. */
const CVD = {
  protanopia: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deuteranopia: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
} as const;

export type Vision = keyof typeof CVD;

function gamma(c: number): number {
  const v = Math.min(1, Math.max(0, c));
  return v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055;
}

export function simulate(color: Rgb, vision: Vision): Rgb {
  const [r, g, b] = [linear(color[0]), linear(color[1]), linear(color[2])];
  const [m0, m1, m2] = CVD[vision];
  const apply = (row: readonly [number, number, number]) => gamma(row[0] * r + row[1] * g + row[2] * b);
  return [apply(m0), apply(m1), apply(m2)];
}

/** CIE76 distance in CIELAB (D65): about 2.3 is just noticeable, 20 clearly apart. */
export function deltaE(a: Rgb, b: Rgb): number {
  const lab = (c: Rgb): [number, number, number] => {
    const [r, g, bl] = [linear(c[0]), linear(c[1]), linear(c[2])];
    const x = (0.4124 * r + 0.3576 * g + 0.1805 * bl) / 0.95047;
    const y = 0.2126 * r + 0.7152 * g + 0.0722 * bl;
    const z = (0.0193 * r + 0.1192 * g + 0.9505 * bl) / 1.08883;
    const f = (t: number) => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);
    return [116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))];
  };
  const [l1, a1, b1] = lab(a);
  const [l2, a2, b2] = lab(b);
  return Math.hypot(l1 - l2, a1 - a2, b1 - b2);
}
