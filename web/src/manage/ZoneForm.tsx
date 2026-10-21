import { useRef, useState } from "react";

import type { Zone, ZoneConfig } from "../api/client";
import { errorText, inputClass } from "../settings/save";
import { useAutofocus } from "../ui/useAutofocus";
import { ZONE_COLORS } from "./zoneColors";

const LABEL = "mono-label text-faint";

/** Every zone that `name` contains, directly or deeper: it cannot be their child. */
function descendants(name: string, zones: readonly Zone[]): Set<string> {
  const out = new Set<string>([name]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const z of zones) {
      if (z.parent && out.has(z.parent) && !out.has(z.name)) {
        out.add(z.name);
        grew = true;
      }
    }
  }
  return out;
}

/** A zone as an object: name, colour, description, the zone it is part of. */
export function ZoneForm({ value, zones, submitLabel, busy, error, note, onSubmit, onCancel }: {
  value: ZoneConfig;
  zones: readonly Zone[];
  submitLabel: string;
  busy: boolean;
  error: unknown;
  /** E.g. what keeps the old name when renaming. */
  note?: string | null;
  onSubmit: (zone: ZoneConfig) => void;
  onCancel: () => void;
}) {
  const form = useRef<HTMLFormElement>(null);
  useAutofocus(form);
  const [name, setName] = useState(value.name);
  const [color, setColor] = useState(value.color ?? null);
  const [description, setDescription] = useState(value.description ?? "");
  const [parent, setParent] = useState(value.parent ?? "");
  const excluded = value.name ? descendants(value.name, zones) : new Set<string>();
  const parents = zones.filter((z) => !excluded.has(z.name) && z.name !== name.trim());

  return (
    <form
      ref={form}
      aria-label={value.name ? `Zone ${value.name}` : "New zone"}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit({ name: name.trim(), color, description: description.trim() || null, parent: parent || null });
      }}
    >
      <label className="block">
        <span className={LABEL}>Name</span>
        <input
          aria-label="Zone name"
          required
          maxLength={100}
          data-autofocus
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
          placeholder="basement rack"
          className={`mt-1 ${inputClass}`}
        />
        {value.name && name.trim() && name.trim() !== value.name ? (
          <span className="mt-1 block text-xs text-faint">
            Renames the zone everywhere: resources, websites, Docker hosts and zones in it.
          </span>
        ) : null}
      </label>
      <fieldset>
        <legend className={LABEL}>Colour</legend>
        <div className="mt-1 flex flex-wrap gap-2" role="radiogroup" aria-label="Colour">
          <button
            type="button"
            role="radio"
            aria-checked={color === null}
            aria-label="No colour"
            onClick={() => {
              setColor(null);
            }}
            className="h-7 w-7 rounded-full border border-line-strong text-xs text-faint aria-checked:ring-2 aria-checked:ring-ember"
          >
            –
          </button>
          {ZONE_COLORS.map((c) => (
            <button
              key={c.value}
              type="button"
              role="radio"
              aria-checked={color === c.value}
              aria-label={c.name}
              onClick={() => {
                setColor(c.value);
              }}
              style={{ background: c.value }}
              className="h-7 w-7 rounded-full aria-checked:ring-2 aria-checked:ring-ember aria-checked:ring-offset-2 aria-checked:ring-offset-raised"
            />
          ))}
        </div>
      </fieldset>
      <label className="block">
        <span className={LABEL}>Part of (optional)</span>
        <select
          aria-label="Part of"
          value={parent}
          onChange={(e) => {
            setParent(e.target.value);
          }}
          className={`mt-1 ${inputClass}`}
        >
          <option value="">No parent zone</option>
          {parent && !parents.some((z) => z.name === parent) ? <option value={parent}>{parent}</option> : null}
          {parents.map((z) => (
            <option key={z.name} value={z.name}>
              {z.name}
            </option>
          ))}
        </select>
      </label>
      <label className="block">
        <span className={LABEL}>Description (optional)</span>
        <input
          aria-label="Description"
          maxLength={200}
          value={description}
          onChange={(e) => {
            setDescription(e.target.value);
          }}
          placeholder="Rack in the basement, UPS backed"
          className={`mt-1 ${inputClass}`}
        />
      </label>
      {note ? <p className="text-sm text-muted">{note}</p> : null}
      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={busy}
          className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60"
        >
          {busy ? "Saving…" : submitLabel}
        </button>
        <button type="button" onClick={onCancel} className="mono-label px-3 py-1.5 text-muted hover:text-fg">
          Cancel
        </button>
      </div>
    </form>
  );
}
