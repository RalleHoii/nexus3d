import { createContext, useContext } from "react";

import { recall } from "../ui/remember";
import { applyTheme, effectiveTheme, type ThemeId } from "./themes";

const LIGHT = "(prefers-color-scheme: light)";

/** The system's light/dark preference; none (old browsers, tests): dark. */
function media(): MediaQueryList | null {
  return typeof window.matchMedia === "function" ? window.matchMedia(LIGHT) : null;
}

export function systemLight(): boolean {
  return media()?.matches ?? false;
}

/** Before React renders: the theme last used in this browser, so nothing flashes. */
export function applyRememberedTheme(): void {
  applyTheme(effectiveTheme(recall("theme"), null));
}

export const ThemeContext = createContext<ThemeId>("neon");

/** The theme in use: the account's, else the installation's, else the system's. */
export function useThemeId(): ThemeId {
  return useContext(ThemeContext);
}
