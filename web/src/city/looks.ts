import { CanvasTexture, RepeatWrapping } from "three";

import type { ResourceType, Status } from "../api/client";
import { THEMES, type ThemeId } from "../theme/themes";

/** Height of the district blocks' top: buildings stand on it, streets lie below. */
export const BASE = 0.35;

export type Part = {
  kind: "box" | "cylinder" | "cone" | "sphere";
  /** Geometry arguments, as three.js takes them. */
  args: (number | boolean)[];
  position: [number, number, number];
  /** The body shows the status; an accent is a small lit detail (lantern, antenna). */
  accent?: boolean;
  /** A detail in the body's colour without windows or hatching (roof units, bands). */
  plain?: boolean;
};

/** The building of a type, from simple volumes: its shape says what it is. */
export function partsOf(type: ResourceType, w: number, d: number, h: number): Part[] {
  switch (type) {
    case "website": // a slim lighthouse with a gallery and a lantern
      return [
        { kind: "cylinder", args: [w * 0.32, w * 0.45, h * 0.82, 14], position: [0, h * 0.41, 0] },
        { kind: "cylinder", args: [w * 0.46, w * 0.46, h * 0.03, 14], position: [0, h * 0.83, 0], plain: true },
        { kind: "sphere", args: [w * 0.34, 14, 10], position: [0, h * 0.9, 0], accent: true },
      ];
    case "dns_record": // a lattice mast with a beacon
      return [
        { kind: "cone", args: [w * 0.5, h, 4, 1, true], position: [0, h / 2, 0] },
        { kind: "box", args: [w * 0.55, h * 0.03, w * 0.55], position: [0, h * 0.45, 0], plain: true },
        { kind: "sphere", args: [w * 0.15, 10, 8], position: [0, h + 0.12, 0], accent: true },
      ];
    case "certificate": // a pavilion with a pointed roof
      return [
        { kind: "box", args: [w, h * 0.55, d], position: [0, h * 0.275, 0] },
        { kind: "cone", args: [Math.max(w, d) * 0.72, h * 0.45, 4], position: [0, h * 0.775, 0], plain: true },
      ];
    case "proxy": // a gate: two pillars and a lintel with a lit sign
      return [
        { kind: "box", args: [w * 0.25, h, d], position: [-w * 0.375, h / 2, 0] },
        { kind: "box", args: [w * 0.25, h, d], position: [w * 0.375, h / 2, 0] },
        { kind: "box", args: [w, h * 0.22, d], position: [0, h * 0.89, 0], plain: true },
        { kind: "box", args: [w * 0.5, h * 0.08, 0.04], position: [0, h * 0.89, d / 2 + 0.02], accent: true },
      ];
    case "database": // a silo with bands and a dome
      return [
        { kind: "cylinder", args: [w / 2, w / 2, h * 0.8, 20], position: [0, h * 0.4, 0] },
        { kind: "cylinder", args: [w * 0.52, w * 0.52, h * 0.04, 20], position: [0, h * 0.25, 0], plain: true },
        { kind: "cylinder", args: [w * 0.52, w * 0.52, h * 0.04, 20], position: [0, h * 0.55, 0], plain: true },
        { kind: "sphere", args: [w / 2, 20, 10, 0, Math.PI * 2, 0, Math.PI / 2], position: [0, h * 0.8, 0], plain: true },
      ];
    case "host": // a hall with roof units and an antenna
      return [
        { kind: "box", args: [w, h, d], position: [0, h / 2, 0] },
        { kind: "box", args: [w * 0.22, h * 0.14, d * 0.3], position: [-w * 0.25, h * 1.07, -d * 0.15], plain: true },
        { kind: "box", args: [w * 0.18, h * 0.12, d * 0.25], position: [w * 0.02, h * 1.06, d * 0.2], plain: true },
        { kind: "cylinder", args: [0.05, 0.05, h * 0.9, 6], position: [w * 0.3, h * 1.45, 0], plain: true },
        { kind: "sphere", args: [0.1, 8, 6], position: [w * 0.3, h * 1.92, 0], accent: true },
      ];
    case "network": // a low switch yard with lit posts
      return [
        { kind: "box", args: [w, h, d], position: [0, h / 2, 0] },
        { kind: "box", args: [0.12, h * 2.6, 0.12], position: [-w * 0.35, h * 1.3, 0], accent: true },
        { kind: "box", args: [0.12, h * 2.6, 0.12], position: [w * 0.35, h * 1.3, 0], accent: true },
      ];
    case "service": // a tower with a crown
    case "container":
      return [
        { kind: "box", args: [w, h, d], position: [0, h / 2, 0] },
        { kind: "box", args: [w * 0.8, h * 0.06, d * 0.8], position: [0, h * 1.03, 0], plain: true },
        { kind: "box", args: [w * 0.3, h * 0.08, d * 0.3], position: [w * 0.15, h * 1.1, -d * 0.1], plain: true },
      ];
    case "vm": // a block with a roof unit
      return [
        { kind: "box", args: [w, h, d], position: [0, h / 2, 0] },
        { kind: "box", args: [w * 0.35, h * 0.12, d * 0.35], position: [-w * 0.15, h * 1.06, 0], plain: true },
      ];
    default: // device: a cabinet with a lit status strip
      return [
        { kind: "box", args: [w, h, d], position: [0, h / 2, 0] },
        { kind: "box", args: [w * 0.7, h * 0.05, 0.03], position: [0, h * 0.8, d / 2 + 0.015], accent: true },
      ];
  }
}

/** The highest point of a building with all its parts (antennas, beacons, crowns): its
 * label floats above it. */
export function topOf(type: ResourceType, w: number, d: number, h: number): number {
  let top = h;
  for (const part of partsOf(type, w, d, h)) {
    const a = part.args as number[];
    const half =
      part.kind === "box"
        ? (a[1] ?? 0) / 2
        : part.kind === "sphere"
          ? (a[0] ?? 0)
          : part.kind === "cone"
            ? (a[1] ?? 0) / 2
            : (a[2] ?? 0) / 2;
    top = Math.max(top, part.position[1] + half);
  }
  return top;
}

const hatches = new Map<string, CanvasTexture>();

/** Diagonal stripes: "degraded" reads without colour too. */
function hatch(color: string, base: string): CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const key = `${color}/${base}`;
  const known = hatches.get(key);
  if (known) return known;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 32;
  const g = canvas.getContext("2d");
  if (!g) return null;
  g.fillStyle = base;
  g.fillRect(0, 0, 32, 32);
  g.strokeStyle = color;
  g.lineWidth = 6;
  for (let i = -32; i < 64; i += 16) {
    g.beginPath();
    g.moveTo(i, 32);
    g.lineTo(i + 32, 0);
    g.stroke();
  }
  const texture = new CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = RepeatWrapping;
  texture.repeat.set(2, 2);
  hatches.set(key, texture);
  return texture;
}

let windowTexture: CanvasTexture | null = null;

/** Lit and dark windows in a fixed pattern: "lit" in the night themes. */
function windows(): CanvasTexture | null {
  if (typeof document === "undefined") return null;
  if (windowTexture) return windowTexture;
  const canvas = document.createElement("canvas");
  canvas.width = 32;
  canvas.height = 64;
  const g = canvas.getContext("2d");
  if (!g) return null;
  g.fillStyle = "#000000";
  g.fillRect(0, 0, 32, 64);
  let seed = 7;
  for (let y = 3; y < 64; y += 8) {
    for (let x = 3; x < 32; x += 8) {
      seed = (seed * 9301 + 49297) % 233280; // fixed, so every visit looks the same
      if (seed / 233280 < 0.62) {
        g.fillStyle = seed % 3 === 0 ? "#9fb4ff" : "#ffffff";
        g.fillRect(x, y, 4, 4);
      }
    }
  }
  windowTexture = new CanvasTexture(canvas);
  windowTexture.wrapS = windowTexture.wrapT = RepeatWrapping;
  return windowTexture;
}

export interface Look {
  body: string;
  emissive: string;
  glow: number;
  /** Windows that light up (the night themes); null: none. */
  windows: CanvasTexture | null;
  edge: string;
  opacity: number;
  hatch: CanvasTexture | null;
  ring: string | null;
}

/** How a status looks in a theme (ADR 0018): lit, amber and hatched, dark with a ring, pale. */
export function lookOf(theme: ThemeId, status: Status): Look {
  const { scene, tokens } = THEMES[theme];
  // Holo blueprint stays see-through, but solid enough to read (maintainer: too see-through).
  const glass = scene.glass ? 0.62 : 1;
  switch (status) {
    case "healthy":
      return {
        body: scene.body,
        emissive: scene.lit,
        glow: scene.monochrome || THEMES[theme].light ? 0 : scene.glass ? 0.6 : 1.1,
        windows: scene.monochrome || THEMES[theme].light || scene.glass ? null : windows(),
        edge: scene.edge,
        opacity: glass,
        hatch: null,
        ring: null,
      };
    case "degraded":
      return {
        body: scene.monochrome ? "#ffffff" : tokens.status.degraded,
        emissive: tokens.status.degraded,
        glow: THEMES[theme].light ? 0 : 0.3,
        windows: null,
        edge: scene.monochrome ? scene.edge : tokens.status.degraded,
        opacity: glass,
        hatch: hatch(scene.monochrome ? "#4a4a4a" : "#00000055", scene.monochrome ? "#ffffff" : tokens.status.degraded),
        ring: null,
      };
    case "down":
      return {
        body: scene.monochrome ? "#111111" : THEMES[theme].light ? "#4a3b33" : "#0c0c10",
        emissive: "#000000",
        glow: 0,
        windows: null,
        edge: scene.monochrome ? "#000000" : tokens.status.down,
        opacity: scene.glass ? 0.75 : 1,
        hatch: null,
        ring: scene.monochrome ? "#000000" : tokens.status.down,
      };
    case "none":
      // No status by nature (a network): plain, neither lit nor pale.
      return {
        body: scene.body,
        emissive: "#000000",
        glow: 0,
        windows: null,
        edge: scene.edge,
        opacity: glass,
        hatch: null,
        ring: null,
      };
    default:
      return {
        body: scene.monochrome ? "#f0f0f0" : tokens.faint,
        emissive: "#000000",
        glow: 0,
        windows: null,
        edge: tokens.faint,
        // Pale, not see-through: "no data" is a fact about a real building.
        opacity: scene.glass ? 0.45 : 1,
        hatch: null,
        ring: null,
      };
  }
}

