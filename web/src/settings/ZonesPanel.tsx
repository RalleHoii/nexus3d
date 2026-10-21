import { useState } from "react";

import type { Zone } from "../api/client";
import { useZones } from "../api/queries";
import { useZoneActions } from "../manage/useZoneActions";
import { ZoneForm } from "../manage/ZoneForm";
import { Panel } from "./kit";
import { errorText, inputClass } from "./save";

/** Zones as objects: every zone in use or declared, to edit, rename or delete. */
export function ZonesPanel() {
  const zones = useZones().data ?? [];
  const actions = useZoneActions();
  /** Name of the zone being edited; "" for a new one. */
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [moveTo, setMoveTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = (action: Promise<void>, done: () => void) => {
    setBusy(true);
    setError(null);
    action.then(
      () => {
        setBusy(false);
        done();
      },
      (e: unknown) => {
        setBusy(false);
        setError(e);
      },
    );
  };
  const current = editing ? zones.find((z) => z.name === editing) : undefined;
  const path = (z: Zone): string => {
    const parent = z.parent ? zones.find((x) => x.name === z.parent) : undefined;
    return parent ? `${path(parent)} › ${z.name}` : z.name;
  };

  return (
    <Panel
      title="Zones"
      intro="A zone is where resources are: a site, a room, a rack, a VPS provider. Renaming one here follows it into every resource, website and Docker host of the console."
    >
      {editing !== null ? (
        <div className="mb-4 rounded-md border border-line-strong bg-bg p-4">
          <ZoneForm
            key={editing}
            value={current ?? { name: editing }}
            zones={zones}
            submitLabel={editing ? "Save" : "Create zone"}
            busy={busy}
            error={error}
            onCancel={() => {
              setEditing(null);
            }}
            onSubmit={(zone) => {
              run(editing ? actions.update(editing, zone) : actions.add(zone), () => {
                setEditing(null);
              });
            }}
          />
        </div>
      ) : (
        <button
          type="button"
          onClick={() => {
            setEditing("");
            setError(null);
          }}
          className="mono-label mb-4 rounded-md border border-line px-2 py-1 text-muted hover:text-fg"
        >
          + New zone
        </button>
      )}
      {zones.length === 0 ? <p className="text-sm text-faint">No zones yet.</p> : null}
      <ul aria-label="Zones" className="divide-y divide-line rounded-md border border-line">
        {zones.map((z) => (
          <li key={z.name} className="space-y-2 px-3 py-2">
            <div className="flex items-center gap-3">
              <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full border border-line" style={{ background: z.color ?? "transparent" }} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm text-fg">{path(z)}</span>
                <span className="mono-label block text-faint">
                  {z.resources} resources{z.declared ? "" : " · named by resources only"}
                  {z.fixed.length ? ` · also ${z.fixed.join(", ")}` : ""}
                </span>
                {z.description ? <span className="block text-xs text-muted">{z.description}</span> : null}
              </span>
              <button
                type="button"
                onClick={() => {
                  setEditing(z.name);
                  setDeleting(null);
                  setError(null);
                }}
                className="mono-label text-muted hover:text-fg"
              >
                Edit
              </button>
              <button
                type="button"
                aria-label={`Delete zone ${z.name}`}
                onClick={() => {
                  setDeleting(deleting === z.name ? null : z.name);
                  setMoveTo("");
                  setError(null);
                }}
                className="mono-label text-muted hover:text-down"
              >
                Delete
              </button>
            </div>
            {deleting === z.name ? (
              <form
                aria-label={`Delete zone ${z.name}`}
                className="flex flex-wrap items-center gap-2 text-sm"
                onSubmit={(event) => {
                  event.preventDefault();
                  run(actions.remove(z.name, z.resources ? moveTo.trim() : undefined), () => {
                    setDeleting(null);
                  });
                }}
              >
                {z.resources ? (
                  <>
                    <span className="text-muted">Move its {z.resources} resources to</span>
                    <input
                      aria-label="Move to zone"
                      list="zones-panel-targets"
                      required
                      value={moveTo}
                      onChange={(e) => {
                        setMoveTo(e.target.value);
                      }}
                      className={`${inputClass} !w-40 !py-1`}
                    />
                    <datalist id="zones-panel-targets">
                      {zones
                        .filter((x) => x.name !== z.name)
                        .map((x) => (
                          <option key={x.name} value={x.name} />
                        ))}
                    </datalist>
                  </>
                ) : (
                  <span className="text-muted">Empty: nothing moves.</span>
                )}
                <button type="submit" disabled={busy} className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:text-down">
                  {z.resources ? "Move and delete" : "Delete"}
                </button>
                {error ? (
                  <p role="alert" className="w-full text-down">
                    {errorText(error)}
                  </p>
                ) : null}
              </form>
            ) : null}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
