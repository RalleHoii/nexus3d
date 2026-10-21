import { useEffect, useId, useRef, useState } from "react";

import type { ManualResource } from "../api/client";
import { errorText, inputClass } from "../settings/save";
import { TYPE_LABEL } from "../topology/vocabulary";
import { parseAddress } from "./address";
import { RELATION_LABEL } from "./relations";
import { buildTemplate, type Row, rowsFor, type Template, TEMPLATES } from "./templates";

const LABEL = "mono-label text-faint";

function initialRows(t: Template, taken: ReadonlySet<string>): Record<string, Row[]> {
  const next: Record<string, Row[]> = {};
  const used = new Set(taken);
  for (const role of t.roles) {
    next[role.id] = rowsFor(role, role.count, [], used);
    for (const r of next[role.id] ?? []) used.add(r.name);
  }
  return next;
}

/**
 * Several resources at once from a template ("Docker host with containers"…): a
 * prefilled form, added as one change.
 */
export function TemplateForm({ initial, zone: initialZone, zones, taken, busy, error, onSubmit, onCancel }: {
  /** Id of the template to start with. */
  initial?: string;
  zone: string | null;
  zones: string[];
  /** Names already used in the source new resources go to. */
  taken: ReadonlySet<string>;
  busy: boolean;
  error: unknown;
  onSubmit: (resources: ManualResource[]) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const start = TEMPLATES.find((t) => t.id === initial) ?? null;
  const [template, setTemplate] = useState<Template | null>(start);
  const [rows, setRows] = useState<Record<string, Row[]>>(() => (start ? initialRows(start, taken) : {}));
  const [zone, setZone] = useState(initialZone ?? "");
  const root = useRef<HTMLDivElement>(null);
  // The keyboard goes on where the choice was made: the first name, or the first template.
  useEffect(() => {
    root.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
  }, [template]);

  const choose = (t: Template) => {
    setTemplate(t);
    setRows(initialRows(t, taken));
  };

  if (!template) {
    return (
      <div ref={root} className="space-y-2" role="group" aria-label="Templates">
        <p className="text-sm text-muted">A prefilled form for several resources, connected the usual way. Change anything before adding.</p>
        {TEMPLATES.map((t, i) => (
          <button
            key={t.id}
            type="button"
            data-autofocus={i === 0 ? true : undefined}
            onClick={() => {
              choose(t);
            }}
            className="block w-full rounded-lg border border-line p-3 text-left hover:border-ember focus-visible:border-ember"
          >
            <span className="block text-sm text-fg">{t.title}</span>
            <span className="mt-0.5 block text-xs text-faint">{t.hint}</span>
          </button>
        ))}
      </div>
    );
  }

  const others = (roleId: string) => new Set([...taken, ...Object.entries(rows).filter(([k]) => k !== roleId).flatMap(([, v]) => v.map((r) => r.name))]);
  const invalid = Object.values(rows).flat().some((r) => "error" in parseAddress(r.address));
  const names = Object.values(rows).flat().map((r) => r.name.trim());
  const duplicate = names.find((n, i) => names.indexOf(n) !== i);

  return (
    <div ref={root}>
    <form
      aria-label={template.title}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (invalid || duplicate) return;
        onSubmit(
          buildTemplate(template, rows, zone.trim() || null, (address) => {
            const parsed = parseAddress(address);
            return "check" in parsed ? parsed.check : null;
          }),
        );
      }}
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-medium text-fg">{template.title}</h3>
        <button
          type="button"
          onClick={() => {
            setTemplate(null);
          }}
          className="mono-label text-muted hover:text-fg"
        >
          Other template
        </button>
      </div>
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
      {template.roles.map((role) => {
        const list = rows[role.id] ?? [];
        const target = role.relation ? template.roles.find((r) => r.id === role.relation?.to) : undefined;
        return (
          <fieldset key={role.id} className="space-y-2 rounded-md border border-line p-3">
            <legend className="px-1 text-sm text-fg">
              {role.label} <span className="mono-label text-faint">{TYPE_LABEL[role.type]}</span>
            </legend>
            {role.min !== role.max ? (
              <label className="flex items-center gap-2 text-sm text-muted">
                Number
                <input
                  type="number"
                  aria-label={`Number of ${role.label.toLowerCase()}`}
                  min={role.min}
                  max={role.max}
                  value={list.length}
                  onChange={(e) => {
                    const n = Math.max(role.min, Math.min(role.max, Number(e.target.value) || 0));
                    setRows({ ...rows, [role.id]: rowsFor(role, n, list, others(role.id)) });
                  }}
                  className={`${inputClass} !w-20`}
                />
              </label>
            ) : null}
            {role.relation && target && list.length ? (
              <p className="text-xs text-faint">
                Each {RELATION_LABEL[role.relation.type].label.toLowerCase()} {rows[target.id]?.[0]?.name || target.label.toLowerCase()}.
              </p>
            ) : null}
            <ul className="space-y-2">
              {list.map((row, i) => (
                <li key={i} className="grid grid-cols-[1fr_1fr] gap-2">
                  <input
                    aria-label={`${role.label} ${String(i + 1)} name`}
                    data-autofocus={role === template.roles[0] && i === 0 ? true : undefined}
                    required
                    maxLength={100}
                    pattern={"[^\\/\\s](.*[^\\/\\s])?"}
                    value={row.name}
                    onChange={(e) => {
                      setRows({ ...rows, [role.id]: list.map((r, k) => (k === i ? { ...r, name: e.target.value } : r)) });
                    }}
                    className={inputClass}
                  />
                  <input
                    aria-label={`${role.label} ${String(i + 1)} address`}
                    aria-invalid={"error" in parseAddress(row.address) ? true : undefined}
                    value={row.address}
                    placeholder="address (optional)"
                    onChange={(e) => {
                      setRows({ ...rows, [role.id]: list.map((r, k) => (k === i ? { ...r, address: e.target.value } : r)) });
                    }}
                    className={`font-mono ${inputClass}`}
                  />
                </li>
              ))}
            </ul>
          </fieldset>
        );
      })}
      {duplicate ? <p className="text-sm text-down">The name {duplicate} is used twice.</p> : null}
      {invalid ? <p className="text-sm text-down">Write an address as a URL or host:port.</p> : null}
      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={busy || invalid || Boolean(duplicate)}
          className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60"
        >
          {busy ? "Adding…" : `Add ${String(names.length)}`}
        </button>
        <button type="button" onClick={onCancel} className="mono-label px-3 py-1.5 text-muted hover:text-fg">
          Cancel
        </button>
      </div>
    </form>
    </div>
  );
}
