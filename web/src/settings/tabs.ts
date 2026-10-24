import type { Role } from "../api/client";

/** The sections of the settings dialog, also offered in the command palette. */
export const SETTINGS_TABS = [
  "Websites",
  "Docker",
  "Proxmox",
  "Servers",
  "By hand",
  "Zones",
  "AI",
  "Demo",
  "Proxy",
  "Backup",
  "Appearance",
  "Alerts",
  "Users",
  "Security",
] as const;

export type SettingsTab = (typeof SETTINGS_TABS)[number];

/** How the sections are grouped in the navigation, with a short hint each. */
export const SETTINGS_GROUPS: { title: string; tabs: { tab: SettingsTab; hint: string }[] }[] = [
  {
    title: "What to watch",
    tabs: [
      { tab: "Websites", hint: "HTTP, DNS and certificates" },
      { tab: "Docker", hint: "Hosts through a socket proxy" },
      { tab: "Proxmox", hint: "Nodes, VMs and containers" },
      { tab: "Servers", hint: "Agents in other networks" },
      { tab: "By hand", hint: "Devices and services" },
      { tab: "Zones", hint: "Sites, rooms, racks" },
    ],
  },
  {
    title: "Console",
    tabs: [
      { tab: "Alerts", hint: "Channels and rules" },
      { tab: "AI", hint: "On or off, and the provider" },
      { tab: "Backup", hint: "Copies, export, import" },
      { tab: "Appearance", hint: "The installation's theme" },
      { tab: "Demo", hint: "Fictional infrastructure" },
      { tab: "Proxy", hint: "Behind a reverse proxy" },
    ],
  },
  {
    title: "People",
    tabs: [
      { tab: "Users", hint: "Accounts, groups, invitations" },
      { tab: "Security", hint: "Two-factor sign-in" },
    ],
  },
];

/** What a role can change there (ADR 0020): operators only zones, viewers nothing. */
export function tabsFor(role: Role): SettingsTab[] {
  if (role === "admin") return [...SETTINGS_TABS];
  if (role === "operator") return ["Zones"];
  return [];
}
