import { useState } from "react";

import type { Zone } from "../api/client";
import { errorText, inputClass } from "../settings/save";
import { Dialog } from "../ui/Dialog";
import type { ZoneActions } from "./useZoneActions";
import { ZoneForm } from "./ZoneForm";

/** Edit, rename or delete a zone: from its context menu, the palette or the settings. */
export function ZoneDialog({ zone, zones, actions, onClose }: {
  /** `null`: a new zone. */
  zone: Zone | null;
  zones: readonly Zone[];
  actions: ZoneActions;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [moveTo, setMoveTo] = useState("");
  const [deleteError, setDeleteError] = useState<unknown>(null);
  const run = (action: Promise<void>, onError: (e: unknown) => void) => {
    setBusy(true);
    action.then(onClose, (e: unknown) => {
      setBusy(false);
      onError(e);
    });
  };
  const empty = zone ? zone.resources === 0 : true;
  const targets = zones.filter((z) => z.name !== zone?.name);
  const fixed = zone?.fixed.length ? zone.fixed : null;

  return (
    <Dialog label={zone ? `Zone ${zone.name}` : "New zone"} onClose={onClose} className="max-w-md">
      <div className="flex items-center justify-between gap-4 border-b border-line px-5 py-4">
        <h2 className="text-lg font-medium tracking-[-0.01em]">{zone ? `Zone ${zone.name}` : "New zone"}</h2>
        <button type="button" onClick={onClose} aria-label="Close" className="rounded p-1 text-muted hover:bg-elev hover:text-fg">
          ✕
        </button>
      </div>
      <div className="space-y-6 overflow-y-auto p-5">
        <ZoneForm
          value={zone ?? { name: "" }}
          zones={zones}
          submitLabel={zone ? "Save" : "Create zone"}
          busy={busy}
          error={error}
          note={fixed ? `Also used by ${fixed.join(", ")} (demo or nexus.yaml): those keep this name when you rename it.` : null}
          onCancel={onClose}
          onSubmit={(next) => {
            setError(null);
            run(zone ? actions.update(zone.name, next) : actions.add(next), setError);
          }}
        />
        {zone ? (
          <form
            aria-label="Delete zone"
            className="space-y-3 border-t border-line pt-4"
            onSubmit={(event) => {
              event.preventDefault();
              setDeleteError(null);
              run(actions.remove(zone.name, empty ? undefined : moveTo), setDeleteError);
            }}
          >
            <h3 className="text-sm font-medium">Delete zone</h3>
            {empty ? (
              <p className="text-sm text-muted">No resources are in this zone.</p>
            ) : (
              <label className="block text-sm text-muted">
                {zone.resources} {zone.resources === 1 ? "resource is" : "resources are"} in it. Move them to
                <input
                  aria-label="Move to zone"
                  list="zone-targets"
                  required
                  maxLength={100}
                  value={moveTo}
                  onChange={(e) => {
                    setMoveTo(e.target.value);
                  }}
                  className={`mt-1 ${inputClass}`}
                />
                <datalist id="zone-targets">
                  {targets.map((z) => (
                    <option key={z.name} value={z.name} />
                  ))}
                </datalist>
              </label>
            )}
            {deleteError ? (
              <p role="alert" className="text-sm text-down">
                {errorText(deleteError)}
              </p>
            ) : null}
            <button
              type="submit"
              disabled={busy || (!empty && !moveTo.trim())}
              className="mono-label rounded-md border border-line px-3 py-1.5 text-muted hover:border-down hover:text-down disabled:opacity-40"
            >
              {empty ? "Delete zone" : "Move and delete"}
            </button>
          </form>
        ) : null}
      </div>
    </Dialog>
  );
}
