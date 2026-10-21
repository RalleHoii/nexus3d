import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import {
  api,
  type ConsoleSettings,
  type ManualResource,
  type ManualSource,
  type SourceConfig,
} from "../api/client";
import { ResourceForm } from "../manage/ResourceForm";
import { TYPE_LABEL } from "../topology/vocabulary";
import { parseCsv } from "./csv";
import { Panel, type PanelProps, Submit } from "./kit";
import { inputClass, useSave } from "./save";

const INVENTORY = "inventory";

/** The console's hand-made source, or a free name for a new one. */
function inventorySource(settings: ConsoleSettings): { current: ManualSource | undefined; name: string } {
  const current = settings.sources.find((s): s is ManualSource => s.kind === "manual");
  if (current) return { current, name: current.name };
  const taken = new Set([...settings.file_sources, ...settings.sources].map((s) => s.name));
  let name = INVENTORY;
  for (let i = 2; taken.has(name); i += 1) name = `${INVENTORY}-${String(i)}`;
  return { current, name };
}

function checkText(r: ManualResource): string {
  const c = r.check;
  if (!c) return "none: status unknown";
  return c.kind === "http" ? `HTTP ${c.url}` : `TCP ${c.host}:${String(c.port)}`;
}

/** References to `name` in its own source: plain, or as `<source>/<name>`. */
function refersTo(ref: string, source: string, name: string): boolean {
  return ref === name || ref === `${source}/${name}`;
}

const EMPTY: ManualResource = { name: "", type: "device", zone: null, depends_on: [], attributes: {} };

export function InventoryPanel({ settings, submitLabel, onSaved, onReload }: PanelProps) {
  const { current, name: sourceName } = inventorySource(settings);
  const [rows, setRows] = useState<ManualResource[]>(current?.resources ?? []);
  const [editing, setEditing] = useState<number | null>(null);
  const [filter, setFilter] = useState("");
  const [csv, setCsv] = useState("");
  const [csvErrors, setCsvErrors] = useState<string[]>([]);
  // Renames and deletions, in order: other sources refer to these rows as <source>/<name>.
  const [changes, setChanges] = useState<{ from: string; to: string | null }[]>([]);
  const save = useSave((sources: SourceConfig[]) => api.setSources(sources, settings.revision));
  const topology = useQuery({ queryKey: ["topology"], queryFn: ({ signal }) => api.topology(signal) });
  const sources = useQuery({ queryKey: ["sources"], queryFn: ({ signal }) => api.sources(signal) });
  const external = useMemo(() => {
    const names = new Map((sources.data ?? []).map((s) => [s.id, s.name]));
    return (topology.data?.resources ?? [])
      .filter((r) => names.get(r.source_id) && names.get(r.source_id) !== sourceName)
      .map((r) => ({ ref: `${names.get(r.source_id) ?? ""}/${r.external_id}`, label: `${r.name} (${names.get(r.source_id) ?? ""})` }));
  }, [topology.data, sources.data, sourceName]);
  const shown = rows
    .map((r, i) => ({ r, i }))
    .filter(({ r }) => `${r.name} ${r.type} ${r.zone ?? ""}`.toLowerCase().includes(filter.toLowerCase()));

  /** Another source's references to this one, after the renames and deletions made here. */
  const followChanges = (s: ManualSource): ManualSource => ({
    ...s,
    resources: (s.resources ?? []).map((r) => {
      let deps = r.depends_on ?? [];
      for (const { from, to } of changes) {
        const ref = `${sourceName}/${from}`;
        deps = to === null ? deps.filter((d) => d !== ref) : deps.map((d) => (d === ref ? `${sourceName}/${to}` : d));
      }
      return deps === r.depends_on ? r : { ...r, depends_on: deps };
    }),
  });

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const mine: ManualSource = { kind: "manual", name: sourceName, zone: current?.zone ?? null, resources: rows };
    // In place, so this source stays the first one declared by hand ("+ Add" uses it).
    const sources: SourceConfig[] = settings.sources.flatMap((s): SourceConfig[] => {
      if (s === current) return rows.length ? [mine] : [];
      return s.kind === "manual" ? [followChanges(s)] : [s];
    });
    if (!current && rows.length) sources.push(mine);
    save.mutate(sources, {
      onSuccess: () => {
        setChanges([]);
        onSaved?.();
      },
    });
  };

  return (
    <Panel
      title="Devices and services by hand"
      intro="Everything Nexus3d cannot discover: routers, switches, a NAS, services without an API. Give a resource an HTTP or TCP check to see its status; without one it shows as unknown."
    >
      <div>
        <div className="flex items-center gap-2">
          <input aria-label="Search resources" placeholder="Search" value={filter} onChange={(e) => { setFilter(e.target.value); }} className={inputClass} />
          <button
            type="button"
            onClick={() => { setEditing(rows.length); }}
            className="mono-label shrink-0 rounded-md border border-line px-2 py-2 text-muted hover:text-fg"
          >
            + Add resource
          </button>
        </div>
        {rows.length === 0 ? <p className="mt-3 text-sm text-faint">Nothing declared yet.</p> : null}
        <ul aria-label="Declared resources" className="mt-3 divide-y divide-line rounded-md border border-line">
          {shown.map(({ r, i }) => (
            <li key={`${r.name}-${String(i)}`} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span className="min-w-0 flex-1 truncate">
                <span className="text-fg">{r.name}</span>{" "}
                <span className="mono-label text-faint">{TYPE_LABEL[r.type]}{r.zone ? ` · ${r.zone}` : ""}</span>
              </span>
              <span className="mono-label hidden truncate normal-case text-muted md:block">{checkText(r)}</span>
              <button type="button" onClick={() => { setEditing(i); }} className="mono-label text-muted hover:text-fg">Edit</button>
              <button
                type="button"
                onClick={() => {
                  const taken = new Set(rows.map((x) => x.name));
                  let copy = `${r.name}-copy`;
                  for (let n = 2; taken.has(copy); n += 1) copy = `${r.name}-copy-${String(n)}`;
                  setEditing(null); // positions shift: never edit the wrong row
                  setRows([...rows.slice(0, i + 1), { ...r, name: copy }, ...rows.slice(i + 1)]);
                }}
                className="mono-label text-muted hover:text-fg"
              >
                Duplicate
              </button>
              <button
                type="button"
                aria-label={`Delete ${r.name}`}
                onClick={() => {
                  setEditing(null);
                  setRows(rows.filter((_, k) => k !== i).map((x) => ({ ...x, depends_on: (x.depends_on ?? []).filter((d) => !refersTo(d, sourceName, r.name)) })));
                  setChanges([...changes, { from: r.name, to: null }]);
                }}
                className="mono-label text-muted hover:text-down"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      </div>
      {editing !== null ? (
        <div className="mt-4 rounded-md border border-line-strong bg-bg p-4">
          <ResourceForm
            key={editing}
            label="Resource"
            submitLabel="Done"
            value={rows[editing] ?? EMPTY}
            options={[
              ...rows.filter((_, k) => k !== editing).map((r) => ({ ref: r.name, label: r.name })),
              ...external,
            ]}
            onCancel={() => { setEditing(null); }}
            onSubmit={(r) => {
              const before = rows[editing]?.name;
              const next = editing < rows.length ? rows.map((x, k) => (k === editing ? r : x)) : [...rows, r];
              // keep dependencies on a renamed resource, in the form they were written
              setRows(before && before !== r.name
                ? next.map((x) => ({
                    ...x,
                    depends_on: (x.depends_on ?? []).map((d) =>
                      d === before ? r.name : d === `${sourceName}/${before}` ? `${sourceName}/${r.name}` : d,
                    ),
                  }))
                : next);
              if (before && before !== r.name) setChanges([...changes, { from: before, to: r.name }]);
              setEditing(null);
            }}
          />
        </div>
      ) : null}
      <form onSubmit={submit}>
        <Submit
          label={submitLabel}
          busy={save.isPending}
          error={save.error}
          saved={save.isSuccess}
          disabled={editing !== null}
          hint="Finish the resource first (Done or Cancel)."
          onReload={onReload}
        />
      </form>
      <details className="mt-5">
        <summary className="mono-label cursor-pointer text-muted">Add many at once (CSV)</summary>
        <p className="mt-2 text-sm text-faint">
          One resource per line: <code>name,type,zone,check</code>, with check empty, <code>tcp:host:port</code> or{" "}
          <code>http:URL</code>. Example: <code>router,device,home,tcp:192.0.2.1:443</code>
        </p>
        <textarea aria-label="CSV" rows={4} value={csv} onChange={(e) => { setCsv(e.target.value); }} className={`mt-2 font-mono ${inputClass}`} />
        <button
          type="button"
          disabled={!csv.trim() || editing !== null}
          title={editing !== null ? "Finish the resource first (Done or Cancel)." : undefined}
          onClick={() => {
            const parsed = parseCsv(csv);
            const taken = new Set(rows.map((r) => r.name));
            const fresh = parsed.rows.filter((r) => !taken.has(r.name));
            const dupes = parsed.rows.filter((r) => taken.has(r.name)).map((r) => `"${r.name}" exists already`);
            setRows([...rows, ...fresh]);
            setCsvErrors([...parsed.errors, ...dupes]);
            if (!parsed.errors.length) setCsv("");
          }}
          className="mono-label mt-2 rounded-md border border-line px-2 py-1 text-muted hover:text-fg disabled:opacity-40"
        >
          Add lines
        </button>
        {csvErrors.length ? (
          <ul role="alert" className="mt-2 space-y-0.5 text-sm text-down">
            {csvErrors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        ) : null}
      </details>
    </Panel>
  );
}
