/** The sections of the settings dialog, also offered in the command palette. */
export const SETTINGS_TABS = ["Websites", "Docker", "By hand", "Zones", "AI", "Demo", "Proxy", "Backup"] as const;

export type SettingsTab = (typeof SETTINGS_TABS)[number];
