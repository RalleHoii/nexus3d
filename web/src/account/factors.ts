import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";

export const ACCOUNT_TABS = ["Two-factor", "Password", "Sessions", "Appearance"] as const;
export type AccountTab = (typeof ACCOUNT_TABS)[number];

/** "Firefox on Linux"-like, from the user agent; the full string is shown as title. */
export function browserOf(agent: string | null | undefined): string {
  if (!agent) return "Unknown browser";
  const browser = /Edg\//.test(agent)
    ? "Edge"
    : /Firefox\//.test(agent)
      ? "Firefox"
      : /Chrome\//.test(agent)
        ? "Chrome"
        : /Safari\//.test(agent)
          ? "Safari"
          : "Browser";
  const system = /Windows/.test(agent)
    ? "Windows"
    : /Android/.test(agent)
      ? "Android"
      : /iPhone|iPad/.test(agent)
        ? "iOS"
        : /Mac OS X/.test(agent)
          ? "macOS"
          : /Linux/.test(agent)
            ? "Linux"
            : null;
  return system ? `${browser} on ${system}` : browser;
}

export function useSecondFactors() {
  return useQuery({ queryKey: ["second-factors"], queryFn: ({ signal }) => api.secondFactors(signal) });
}
