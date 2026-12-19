import { type ComponentType, useId, useState } from "react";

import { Dialog } from "../ui/Dialog";

import { AppearancePanel } from "../theme/AppearancePanels";
import { AiPanel } from "./AiPanel";
import { BackupPanel } from "./BackupPanel";
import { InventoryPanel } from "./InventoryPanel";
import { ProxmoxPanel } from "./ProxmoxPanel";
import {
  DemoPanel,
  DockerPanel,
  type PanelProps,
  ProxyPanel,
  WebsitesPanel,
} from "./panels";
import { useRole } from "../auth/session";
import { AlertsPanel } from "./AlertsPanel";
import { SecurityPanel } from "./SecurityPanel";
import { ServersPanel } from "./ServersPanel";
import { SETTINGS_GROUPS, type SettingsTab, tabsFor } from "./tabs";
import { UsersPanel } from "./UsersPanel";
import { useSettings } from "./useSettings";
import { ZonesPanel } from "./ZonesPanel";

const PANELS: Record<SettingsTab, ComponentType<PanelProps>> = {
  Websites: WebsitesPanel,
  Docker: DockerPanel,
  Proxmox: ProxmoxPanel,
  Servers: ServersPanel,
  "By hand": InventoryPanel,
  Zones: ZonesPanel,
  AI: AiPanel,
  Demo: DemoPanel,
  Proxy: ProxyPanel,
  Backup: BackupPanel,
  Appearance: AppearancePanel,
  Alerts: AlertsPanel,
  Users: UsersPanel,
  Security: SecurityPanel,
};

export function SettingsDialog({ onClose, initialTab }: { onClose: () => void; initialTab?: string }) {
  const { data, refetch } = useSettings();
  const role = useRole();
  const allowed = new Set(tabsFor(role));
  // The navigation in groups, with what this role may open.
  const groups = SETTINGS_GROUPS.map((g) => ({ ...g, tabs: g.tabs.filter((t) => allowed.has(t.tab)) })).filter(
    (g) => g.tabs.length > 0,
  );
  const order = groups.flatMap((g) => g.tabs.map((t) => t.tab));
  const [tab, setTab] = useState<SettingsTab>(() =>
    order.includes(initialTab as SettingsTab) ? (initialTab as SettingsTab) : (order[0] ?? "Websites"),
  );
  // A new generation starts the panel over from the stored state (after a 409).
  const [generation, setGeneration] = useState(0);
  const id = useId();
  const Panel = PANELS[tab];
  const reload = () => {
    void refetch().then(() => {
      setGeneration((g) => g + 1);
    });
  };
  const go = (next: SettingsTab, focus = false) => {
    setTab(next);
    if (focus) document.getElementById(`${id}-${next}`)?.focus();
  };

  return (
    <Dialog label="Settings" onClose={onClose} className="h-[min(88svh,860px)] max-w-5xl">
      <div className="flex min-h-0 flex-1">
        <nav aria-label="Settings" className="hidden w-60 shrink-0 flex-col overflow-y-auto border-r border-line bg-bg/40 sm:flex">
          <h2 className="px-5 pb-2 pt-5 text-lg font-medium tracking-[-0.01em]">Settings</h2>
          <div
            role="tablist"
            aria-label="Settings sections"
            aria-orientation="vertical"
            className="flex flex-col pb-4"
            onKeyDown={(event) => {
              const at = order.indexOf(tab);
              const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
              if (step !== undefined) {
                event.preventDefault();
                go(order[(at + step + order.length) % order.length] ?? tab, true);
              } else if (event.key === "Home" || event.key === "End") {
                event.preventDefault();
                go((event.key === "Home" ? order[0] : order[order.length - 1]) ?? tab, true);
              }
            }}
          >
            {groups.map((group) => (
              <div key={group.title} role="presentation" className="mt-3">
                <p role="presentation" className="mono-label px-5 pb-1 text-faint">
                  {group.title}
                </p>
                {group.tabs.map(({ tab: t, hint }) => (
                  <button
                    key={t}
                    id={`${id}-${t}`}
                    type="button"
                    role="tab"
                    aria-selected={t === tab}
                    aria-controls={`${id}-panel`}
                    tabIndex={t === tab ? 0 : -1}
                    onClick={() => {
                      go(t);
                    }}
                    className="group mx-2 flex flex-col rounded-md px-3 py-1.5 text-left hover:bg-elev aria-selected:bg-elev"
                  >
                    <span className="text-sm text-muted group-hover:text-fg group-aria-selected:text-fg">{t}</span>
                    <span aria-hidden className="text-xs text-faint">
                      {hint}
                    </span>
                  </button>
                ))}
              </div>
            ))}
          </div>
        </nav>
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-center justify-between gap-4 border-b border-line px-4 py-3 sm:border-b-0 sm:pb-0">
            {/* Narrow screens: the sections as a list to pick from. */}
            <select
              aria-label="Settings section"
              value={tab}
              onChange={(event) => {
                go(event.target.value as SettingsTab);
              }}
              className="rounded-md border border-line-control bg-bg px-2 py-1.5 text-sm sm:hidden"
            >
              {groups.map((group) => (
                <optgroup key={group.title} label={group.title}>
                  {group.tabs.map(({ tab: t }) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            <span className="hidden sm:block" />
            <button
              type="button"
              data-autofocus
              onClick={onClose}
              aria-label="Close settings"
              className="shrink-0 rounded p-1 text-muted hover:bg-elev hover:text-fg"
            >
              ✕
            </button>
          </div>
          <div
            id={`${id}-panel`}
            role="tabpanel"
            aria-labelledby={`${id}-${tab}`}
            className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-5 pb-8 pt-2 sm:px-10"
          >
            <div className="mx-auto max-w-3xl">
              {data ? (
                <Panel key={`${tab}:${String(generation)}`} settings={data} submitLabel="Save" onReload={reload} />
              ) : null}
            </div>
          </div>
        </div>
      </div>
    </Dialog>
  );
}
