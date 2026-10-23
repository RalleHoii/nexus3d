import { type ComponentType, useState } from "react";

import { Dialog } from "../ui/Dialog";

import { BackupPanel } from "./BackupPanel";
import { InventoryPanel } from "./InventoryPanel";
import {
  AssistantPanel,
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
import { type SettingsTab, tabsFor } from "./tabs";
import { UsersPanel } from "./UsersPanel";
import { useSettings } from "./useSettings";
import { ZonesPanel } from "./ZonesPanel";

interface Tab {
  label: SettingsTab;
  Panel: ComponentType<PanelProps>;
}

const PANELS: Record<SettingsTab, ComponentType<PanelProps>> = {
  Websites: WebsitesPanel,
  Docker: DockerPanel,
  Servers: ServersPanel,
  "By hand": InventoryPanel,
  Zones: ZonesPanel,
  AI: AssistantPanel,
  Demo: DemoPanel,
  Proxy: ProxyPanel,
  Backup: BackupPanel,
  Alerts: AlertsPanel,
  Users: UsersPanel,
  Security: SecurityPanel,
};
const FIRST: Tab = { label: "Websites", Panel: WebsitesPanel };

export function SettingsDialog({ onClose, initialTab }: { onClose: () => void; initialTab?: string }) {
  const { data, refetch } = useSettings();
  const role = useRole();
  const TABS: Tab[] = tabsFor(role).map((label) => ({ label, Panel: PANELS[label] }));
  const [tab, setTab] = useState(() => Math.max(0, TABS.findIndex((t) => t.label === initialTab)));
  // A new generation starts the panel over from the stored state (after a 409).
  const [generation, setGeneration] = useState(0);
  const current = TABS[tab] ?? FIRST;
  const { Panel } = current;
  const reload = () => {
    void refetch().then(() => {
      setGeneration((g) => g + 1);
    });
  };

  return (
    <Dialog label="Settings" onClose={onClose} className="max-w-3xl">
      <div className="flex items-center justify-between gap-4 border-b border-line p-4">
        {/* Twelve sections are wider than the dialog: the bar scrolls, not the dialog. */}
        <div role="tablist" aria-label="Settings sections" className="flex min-w-0 overflow-x-auto rounded-md border border-line p-0.5">
          {TABS.map((t, i) => [
            // Sources first, then what applies to the whole console.
            t.label === "AI" || t.label === "Alerts" ? <span key={`divider-${t.label}`} aria-hidden className="mx-1 my-1 w-px bg-line" /> : null,
            <button
              key={t.label}
              type="button"
              role="tab"
              aria-selected={i === tab}
              onClick={() => {
                setTab(i);
              }}
              className="mono-label whitespace-nowrap rounded px-2.5 py-1 text-muted aria-selected:bg-elev aria-selected:text-fg"
            >
              {t.label}
            </button>,
          ])}
        </div>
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
      <div className="min-w-0 overflow-y-auto overflow-x-hidden p-6" role="tabpanel">
        {data ? (
          <Panel key={`${current.label}:${String(generation)}`} settings={data} submitLabel="Save" onReload={reload} />
        ) : null}
      </div>
    </Dialog>
  );
}
