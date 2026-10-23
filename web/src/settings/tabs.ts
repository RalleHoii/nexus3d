import type { Role } from "../api/client";

/** The sections of the settings dialog, also offered in the command palette. */
export const SETTINGS_TABS = [
  "Websites",
  "Docker",
  "Servers",
  "By hand",
  "Zones",
  "AI",
  "Demo",
  "Proxy",
  "Backup",
  "Alerts",
  "Users",
  "Security",
] as const;

export type SettingsTab = (typeof SETTINGS_TABS)[number];

/** What a role can change there (ADR 0020): operators only zones, viewers nothing. */
export function tabsFor(role: Role): SettingsTab[] {
  if (role === "admin") return [...SETTINGS_TABS];
  if (role === "operator") return ["Zones"];
  return [];
}
