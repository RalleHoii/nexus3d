import { useId, useRef, useState } from "react";

import type { ManualResource, ResourceType } from "../api/client";
import { errorText, inputClass } from "../settings/save";
import { RESOURCE_TYPES, TYPE_LABEL } from "../topology/vocabulary";
import { useAutofocus } from "../ui/useAutofocus";
import { addressOf, describeCheck, parseAddress } from "./address";
import { attributesText, parseAttributes } from "./attributes";

export interface DependencyOption {
  ref: string;
  label: string;
}

const LABEL = "mono-label text-faint";

/**
 * The form for a device or service declared by hand, in the Add dialog, the detail
 * panel and the settings table. Name, type and an address are enough; the rest is
 * optional and folded away.
 */
export function ResourceForm({
  label,
  value,
  options,
  zones = [],
  submitLabel,
  busy = false,
  error = null,
  focus = "name",
  narrow = false,
  onSubmit,
  onCancel,
}: {
  label: string;
  value: ManualResource;
  /** Possible dependencies (without the resource itself). */
  options: DependencyOption[];
  zones?: string[];
  submitLabel: string;
  busy?: boolean;
  error?: unknown;
  focus?: "name" | "dependency";
  /** One column, for the detail panel. */
  narrow?: boolean;
  onSubmit: (resource: ManualResource) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  useAutofocus(form);
  const [name, setName] = useState(value.name);
  const [type, setType] = useState<ResourceType>(value.type);
  const [zone, setZone] = useState(value.zone ?? "");
  const [address, setAddress] = useState(addressOf(value.check));
  const [deps, setDeps] = useState<string[]>(value.depends_on ?? []);
  const [dep, setDep] = useState("");
  const [attrs, setAttrs] = useState(attributesText(value.attributes));
  const [more, setMore] = useState(focus === "dependency" || Boolean(value.depends_on?.length) || Boolean(Object.keys(value.attributes ?? {}).length));
  const parsed = parseAddress(address);
  const labelOf = new Map(options.map((o) => [o.ref, o.label]));
  const available = options.filter((o) => !deps.includes(o.ref) && o.ref !== name.trim());

  const addDependency = () => {
    const ref = dep.trim();
    if (ref && !deps.includes(ref)) setDeps([...deps, ref]);
    setDep("");
  };

  return (
    <form
      ref={form}
      aria-label={label}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if ("error" in parsed) return;
        let check = parsed.check;
        // Not editable here: keep accepted status codes set in nexus.yaml or an import.
        if (check?.kind === "http" && value.check?.kind === "http" && value.check.expect_status?.length) {
          check = { ...check, expect_status: value.check.expect_status };
        }
        onSubmit({
          name: name.trim(),
          type,
          zone: zone.trim() || null,
          attributes: parseAttributes(attrs, value.attributes),
          check,
          depends_on: deps,
        });
      }}
    >
      <div className={narrow ? "space-y-3" : "grid grid-cols-[1fr_11rem] gap-3"}>
        <label className="block">
          <span className={LABEL}>Name</span>
          <input
            aria-label="Name"
            required
            maxLength={100}
            pattern={"[^\\/\\s](.*[^\\/\\s])?"}
            title="No / and no space at the start or end"
            data-autofocus={focus === "name" ? true : undefined}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
            }}
            placeholder="router"
            className={`mt-1 ${inputClass}`}
          />
        </label>
        <label className="block">
          <span className={LABEL}>Type</span>
          <select
            aria-label="Type"
            value={type}
            onChange={(e) => {
              setType(e.target.value as ResourceType);
            }}
            className={`mt-1 ${inputClass}`}
          >
            {RESOURCE_TYPES.map((t) => (
              <option key={t} value={t}>
                {TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="block">
        <span className={LABEL}>Address to check (optional)</span>
        <input
          aria-label="Address"
          aria-describedby={`${id}-address`}
          aria-invalid={"error" in parsed ? true : undefined}
          value={address}
          onChange={(e) => {
            setAddress(e.target.value);
          }}
          placeholder="https://nas.example/ or 192.0.2.10:22"
          className={`mt-1 font-mono ${inputClass}`}
        />
        <span id={`${id}-address`} className={`mt-1 block text-xs ${"error" in parsed ? "text-down" : "text-faint"}`}>
          {"error" in parsed ? parsed.error : describeCheck(parsed.check)}
        </span>
      </label>
      <label className="block">
        <span className={LABEL}>Zone (optional)</span>
        <input
          aria-label="Zone"
          list={`${id}-zones`}
          maxLength={100}
          value={zone}
          onChange={(e) => {
            setZone(e.target.value);
          }}
          placeholder="the source's zone"
          className={`mt-1 ${inputClass}`}
        />
        <datalist id={`${id}-zones`}>
          {zones.map((z) => (
            <option key={z} value={z} />
          ))}
        </datalist>
      </label>

      <div>
        <button
          type="button"
          aria-expanded={more}
          onClick={() => {
            setMore(!more);
          }}
          className="mono-label text-muted hover:text-fg"
        >
          {more ? "▾" : "▸"} Dependencies and attributes
          {!more && deps.length ? ` (${String(deps.length)})` : ""}
        </button>
        {more ? (
          <div className="mt-3 space-y-4">
            <div>
              <span className={LABEL}>Depends on</span>
              {deps.length ? (
                <ul className="mt-1 flex flex-wrap gap-1.5" aria-label="Dependencies">
                  {deps.map((d) => (
                    <li key={d} className="flex items-center gap-1 rounded border border-line px-2 py-0.5 text-sm text-muted">
                      {labelOf.get(d) ?? d}
                      <button
                        type="button"
                        aria-label={`Remove dependency ${d}`}
                        onClick={() => {
                          setDeps(deps.filter((x) => x !== d));
                        }}
                        className="text-faint hover:text-fg"
                      >
                        ✕
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-xs text-faint">What fails when this fails? Pick what it needs.</p>
              )}
              <div className="mt-2 flex gap-2">
                <input
                  aria-label="Add dependency"
                  list={`${id}-deps`}
                  data-autofocus={focus === "dependency" ? true : undefined}
                  value={dep}
                  placeholder="name, or source/resource"
                  onChange={(e) => {
                    setDep(e.target.value);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault(); // add, do not submit
                      addDependency();
                    }
                  }}
                  className={inputClass}
                />
                <datalist id={`${id}-deps`}>
                  {available.map((o) => (
                    <option key={o.ref} value={o.ref}>
                      {o.label}
                    </option>
                  ))}
                </datalist>
                <button
                  type="button"
                  disabled={!dep.trim()}
                  onClick={addDependency}
                  className="mono-label rounded-md border border-line px-2 text-muted hover:text-fg disabled:opacity-40"
                >
                  Add
                </button>
              </div>
            </div>
            <label className="block">
              <span className={LABEL}>Attributes (key=value per line, no secrets)</span>
              <textarea
                aria-label="Attributes"
                rows={3}
                value={attrs}
                onChange={(e) => {
                  setAttrs(e.target.value);
                }}
                placeholder="ip=192.0.2.10"
                className={`mt-1 font-mono ${inputClass}`}
              />
            </label>
          </div>
        ) : null}
      </div>

      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={busy || "error" in parsed}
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
