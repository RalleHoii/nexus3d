import { useState } from "react";

import type { ConsoleSettings, ManualResource, ManualSource, Zone } from "../api/client";
import { useAiHidden } from "../api/queries";
import { BackupPanel } from "../settings/BackupPanel";
import { Dialog } from "../ui/Dialog";
import { DescribeForm } from "./DescribeForm";
import { DockerForm } from "./DockerForm";
import type { AddKind, AddPreset } from "./menus";
import { defaultManualSource } from "./options";
import { type DependencyOption, ResourceForm } from "./ResourceForm";
import { TemplateForm } from "./TemplateForm";
import { useToasts } from "./toast";
import type { ResourceActions } from "./useResourceActions";
import type { ZoneActions } from "./useZoneActions";
import { WebsiteForm } from "./WebsiteForm";
import { ZoneForm } from "./ZoneForm";

const CHOICES: { kind: AddKind; label: string; hint: string }[] = [
  { kind: "website", label: "Website", hint: "HTTP status, DNS, certificate" },
  { kind: "device", label: "Device or service", hint: "Router, NAS, anything by hand" },
  { kind: "template", label: "From a template", hint: "A host with containers, a network…" },
  { kind: "describe", label: "Describe (AI)", hint: "In your words, as a proposal to review" },
  { kind: "zone", label: "Zone", hint: "A place: site, room, rack" },
  { kind: "docker", label: "Docker host", hint: "Containers through a socket proxy" },
  { kind: "import", label: "Import", hint: "A configuration file" },
];

/** A running action: busy while it runs, its error until the next try. */
function useAttempt() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const attempt = (action: () => Promise<void>, onDone: () => void) => {
    setBusy(true);
    setError(null);
    action().then(
      () => {
        setBusy(false);
        onDone();
      },
      (e: unknown) => {
        setBusy(false);
        setError(e);
      },
    );
  };
  return { busy, error, attempt, reset: () => { setError(null); } };
}

/**
 * "+ Add": everything Nexus3d can watch, in one place. Opened from the header (N),
 * the context menu of a zone (with the zone filled in) and the command palette.
 */
export function AddDialog({ preset, settings, actions, zoneActions, options, zones, zoneList, onClose, admin = true }: {
  preset: AddPreset;
  /** Docker hosts and imports change the settings: administrators only. */
  admin?: boolean;
  settings: ConsoleSettings | undefined;
  actions: ResourceActions;
  zoneActions: ZoneActions;
  options: DependencyOption[];
  zones: string[];
  zoneList: readonly Zone[];
  onClose: () => void;
}) {
  const aiHidden = useAiHidden();
  const choices = CHOICES.filter(
    (c) => (admin || (c.kind !== "docker" && c.kind !== "import")) && !(aiHidden && c.kind === "describe"),
  );
  const [kind, setKind] = useState<AddKind>(() => {
    const wanted = preset.kind ?? (preset.zone ? "device" : "website");
    return choices.some((c) => c.kind === wanted) ? wanted : "website";
  });
  const { busy, error, attempt, reset } = useAttempt();
  const toasts = useToasts();
  const choose = (next: AddKind) => {
    setKind(next);
    reset();
  };
  const empty: ManualResource = { name: "", type: "device", zone: preset.zone ?? null, depends_on: [], attributes: {} };
  const inventory = defaultManualSource(settings);
  const taken = new Set(
    settings?.sources
      .find((s): s is ManualSource => s.kind === "manual" && s.name === inventory)
      ?.resources?.map((r) => r.name),
  );

  return (
    <Dialog label="Add" onClose={onClose} className="max-w-2xl">
      <div className="flex items-center justify-between gap-4 border-b border-line px-5 py-4">
        <h2 className="text-lg font-medium tracking-[-0.01em]">Add to Nexus3d</h2>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 text-muted hover:bg-elev hover:text-fg">
          ✕
        </button>
      </div>
      <div
        role="tablist"
        aria-label="What to add"
        className="grid grid-cols-2 gap-2 border-b border-line p-3 sm:grid-cols-4"
        onKeyDown={(event) => {
          if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
          event.preventDefault();
          const at = choices.findIndex((c) => c.kind === kind);
          const next = choices[(at + (event.key === "ArrowRight" ? 1 : choices.length - 1)) % choices.length];
          if (next) {
            choose(next.kind);
            document.getElementById(`add-tab-${next.kind}`)?.focus();
          }
        }}
      >
        {choices.map((c) => (
          <button
            key={c.kind}
            id={`add-tab-${c.kind}`}
            type="button"
            role="tab"
            aria-selected={kind === c.kind}
            tabIndex={kind === c.kind ? 0 : -1}
            onClick={() => {
              choose(c.kind);
            }}
            className="rounded-lg border border-line p-3 text-left hover:border-line-strong aria-selected:border-ember aria-selected:bg-ember/5"
          >
            <span className="block text-sm text-fg">{c.label}</span>
            <span className="mt-0.5 block text-xs text-faint">{c.hint}</span>
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-labelledby={`add-tab-${kind}`} className="overflow-y-auto p-5">
        {kind === "website" ? (
          <WebsiteForm
            key="website"
            label="New website"
            submitLabel="Add website"
            busy={busy}
            error={error}
            onCancel={onClose}
            onSubmit={({ url, name, expect_status }) => {
              attempt(() => actions.addWebsite(url, name, expect_status), onClose);
            }}
          />
        ) : kind === "device" ? (
          <ResourceForm
            key="device"
            label="New device or service"
            value={empty}
            options={options}
            zones={zones}
            submitLabel="Add"
            busy={busy}
            error={error}
            onCancel={onClose}
            onSubmit={(resource) => {
              attempt(() => actions.addManual(resource), onClose);
            }}
          />
        ) : kind === "template" ? (
          <TemplateForm
            key="template"
            initial={preset.template}
            zone={preset.zone ?? null}
            zones={zones}
            taken={taken}
            busy={busy}
            error={error}
            onCancel={onClose}
            onSubmit={(resources) => {
              attempt(() => actions.addMany(resources), onClose);
            }}
          />
        ) : kind === "describe" ? (
          <DescribeForm key="describe" onCancel={onClose} onApplied={onClose} />
        ) : kind === "zone" ? (
          <ZoneForm
            key="zone"
            value={{ name: "", parent: preset.zone ?? null }}
            zones={zoneList}
            submitLabel="Create zone"
            busy={busy}
            error={error}
            onCancel={onClose}
            onSubmit={(zone) => {
              attempt(() => zoneActions.add(zone), onClose);
            }}
          />
        ) : !settings ? (
          <p className="text-sm text-muted">Loading…</p>
        ) : kind === "docker" ? (
          <DockerForm
            settings={settings}
            onAdded={(name) => {
              toasts.show({ message: `Added ${name}: containers appear after the first sync`, tone: "success" });
              onClose();
            }}
            onCancel={onClose}
          />
        ) : (
          <BackupPanel settings={settings} importOnly defaultMode="merge" submitLabel="Import" onSaved={onClose} />
        )}
      </div>
    </Dialog>
  );
}
