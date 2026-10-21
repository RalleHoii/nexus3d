import { type ComponentType, useEffect, useRef, useState } from "react";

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
import { SETTINGS_TABS, type SettingsTab } from "./tabs";
import { useSettings } from "./useSettings";

interface Tab {
  label: SettingsTab;
  Panel: ComponentType<PanelProps>;
}

const PANELS: Record<SettingsTab, ComponentType<PanelProps>> = {
  Websites: WebsitesPanel,
  Docker: DockerPanel,
  "By hand": InventoryPanel,
  AI: AssistantPanel,
  Demo: DemoPanel,
  Proxy: ProxyPanel,
  Backup: BackupPanel,
};
const TABS: Tab[] = SETTINGS_TABS.map((label) => ({ label, Panel: PANELS[label] }));
const FIRST: Tab = { label: "Websites", Panel: WebsitesPanel };

export function SettingsDialog({ onClose, initialTab }: { onClose: () => void; initialTab?: string }) {
  const { data } = useSettings();
  const [tab, setTab] = useState(() => Math.max(0, TABS.findIndex((t) => t.label === initialTab)));
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    close.current?.focus();
    return () => {
      opener?.focus();
    };
  }, []);
  const current = TABS[tab] ?? FIRST;
  const { Panel } = current;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Settings"
      className="fixed inset-0 z-50 grid place-items-center bg-bg/70 p-6"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
        }
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[90svh] w-full max-w-2xl flex-col rounded-xl border border-line-strong bg-raised shadow-[0_40px_80px_-30px_rgb(0_0_0/0.9)]">
        <div className="flex items-center justify-between gap-4 border-b border-line p-4">
          <div role="tablist" aria-label="Settings sections" className="flex rounded-md border border-line p-0.5">
            {TABS.map((t, i) => [
              // Sources first, then what applies to the whole console.
              t.label === "AI" ? <span key="divider" aria-hidden className="mx-1 my-1 w-px bg-line" /> : null,
              <button
                key={t.label}
                type="button"
                role="tab"
                aria-selected={i === tab}
                onClick={() => {
                  setTab(i);
                }}
                className="mono-label rounded px-2.5 py-1 text-muted aria-selected:bg-elev aria-selected:text-fg"
              >
                {t.label}
              </button>,
            ])}
          </div>
          <button
            ref={close}
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="rounded p-1 text-muted hover:bg-elev hover:text-fg"
          >
            ✕
          </button>
        </div>
        <div className="overflow-y-auto p-6" role="tabpanel">
          {data ? <Panel key={current.label} settings={data} submitLabel="Save" /> : null}
        </div>
      </div>
    </div>
  );
}
