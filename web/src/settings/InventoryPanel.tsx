import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import {
  api,
  type ConsoleSettings,
  type ManualResource,
  type ManualSource,
  type ResourceType,
  type SourceConfig,
} from "../api/client";
import { RESOURCE_TYPES, TYPE_LABEL } from "../topology/vocabulary";
import { parseCsv } from "./csv";
import { Panel, type PanelProps, Submit, TextField } from "./kit";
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

function attributesText(r: ManualResource): string {
  return Object.entries(r.attributes ?? {})
    .map(([k, v]) => `${k}=${String(v)}`)
    .join("\n");
}

type Attributes = NonNullable<ManualResource["attributes"]>;

/** `key=value` lines; values that were not changed keep their type (number, boolean). */
function parseAttributes(text: string, before: Attributes = {}): Attributes {
  const out: Attributes = {};
  for (const line of text.split(/\r?\n/)) {
    const at = line.indexOf("=");
    if (at <= 0) continue;
    const key = line.slice(0, at).trim();
    const value = line.slice(at + 1).trim();
    const old = before[key];
    out[key] = old !== undefined && String(old) === value ? old : value;
  }
  return out;
}

/** References to `name` in its own source: plain, or as `<source>/<name>`. */
function refersTo(ref: string, source: string, name: string): boolean {
  return ref === name || ref === `${source}/${name}`;
}

function ResourceEditor({ value, localNames, external, onDone, onCancel }: {
  value: ManualResource;
  localNames: string[];
  external: { ref: string; label: string }[];
  onDone: (r: ManualResource) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(value.name);
  const [type, setType] = useState<ResourceType>(value.type);
  const [zone, setZone] = useState(value.zone ?? "");
  const [kind, setKind] = useState<"none" | "http" | "tcp">(value.check?.kind ?? "none");
  const [url, setUrl] = useState(value.check?.kind === "http" ? value.check.url : "");
  const [host, setHost] = useState(value.check?.kind === "tcp" ? value.check.host : "");
  const [port, setPort] = useState(value.check?.kind === "tcp" ? String(value.check.port) : "");
  const [deps, setDeps] = useState<string[]>(value.depends_on ?? []);
  const [dep, setDep] = useState("");
  const [attrs, setAttrs] = useState(attributesText(value));
  const options = [
    ...localNames.filter((n) => n !== name).map((n) => ({ ref: n, label: n })),
    ...external,
  ].filter((o) => !deps.includes(o.ref));

  return (
    <form
      aria-label="Resource"
      className="space-y-3 rounded-md border border-line-strong bg-bg p-4"
      onSubmit={(event) => {
        event.preventDefault();
        onDone({
          name: name.trim(),
          type,
          zone: zone.trim() || null,
          attributes: parseAttributes(attrs, value.attributes),
          check:
            kind === "http"
              ? {
                  kind: "http",
                  url: url.trim(),
                  // not editable here: keep what was set (in nexus.yaml or an import)
                  ...(value.check?.kind === "http" && value.check.expect_status?.length
                    ? { expect_status: value.check.expect_status }
                    : {}),
                }
            : kind === "tcp" ? { kind: "tcp", host: host.trim(), port: Number(port) }
            : null,
          depends_on: deps,
        });
      }}
    >
      <div className="grid grid-cols-[1fr_10rem_10rem] gap-2">
        <TextField label="Name" required value={name} onChange={(e) => { setName(e.target.value); }} />
        <label className="block">
          <span className="mono-label text-faint">Type</span>
          <select aria-label="Type" value={type} onChange={(e) => { setType(e.target.value as ResourceType); }} className={`mt-1 ${inputClass}`}>
            {RESOURCE_TYPES.map((t) => (
              <option key={t} value={t}>{TYPE_LABEL[t]}</option>
            ))}
          </select>
        </label>
        <TextField label="Zone" placeholder="source zone" value={zone} onChange={(e) => { setZone(e.target.value); }} />
      </div>
      <div className="grid grid-cols-[10rem_1fr_7rem] items-end gap-2">
        <label className="block">
          <span className="mono-label text-faint">Check</span>
          <select aria-label="Check" value={kind} onChange={(e) => { setKind(e.target.value as "none" | "http" | "tcp"); }} className={`mt-1 ${inputClass}`}>
            <option value="none">None</option>
            <option value="http">HTTP</option>
            <option value="tcp">TCP port</option>
          </select>
        </label>
        {kind === "http" ? (
          <TextField label="URL" type="url" required placeholder="https://nas.example/" value={url} onChange={(e) => { setUrl(e.target.value); }} />
        ) : kind === "tcp" ? (
          <>
            <TextField label="Host" required placeholder="192.0.2.1" value={host} onChange={(e) => { setHost(e.target.value); }} />
            <TextField label="Port" required inputMode="numeric" pattern="\d{1,5}" value={port} onChange={(e) => { setPort(e.target.value); }} />
          </>
        ) : (
          <p className="pb-2 text-sm text-faint">Without a check the status stays unknown.</p>
        )}
      </div>
      <div>
        <span className="mono-label text-faint">Depends on</span>
        <ul className="mt-1 flex flex-wrap gap-1.5" aria-label="Dependencies">
          {deps.map((d) => (
            <li key={d} className="mono-label flex items-center gap-1 rounded border border-line px-2 py-0.5 normal-case text-muted">
              {d}
              <button type="button" aria-label={`Remove dependency ${d}`} onClick={() => { setDeps(deps.filter((x) => x !== d)); }} className="text-faint hover:text-fg">✕</button>
            </li>
          ))}
        </ul>
        <div className="mt-2 flex gap-2">
          <input aria-label="Add dependency" list="dependency-options" value={dep} placeholder="name, or source/resource" onChange={(e) => { setDep(e.target.value); }} className={inputClass} />
          <datalist id="dependency-options">
            {options.map((o) => (
              <option key={o.ref} value={o.ref}>{o.label}</option>
            ))}
          </datalist>
          <button
            type="button"
            disabled={!dep.trim()}
            onClick={() => {
              setDeps([...deps, dep.trim()]);
              setDep("");
            }}
            className="mono-label rounded-md border border-line px-2 text-muted hover:text-fg disabled:opacity-40"
          >
            Add
          </button>
        </div>
      </div>
      <label className="block">
        <span className="mono-label text-faint">Attributes (key=value per line, no secrets)</span>
        <textarea aria-label="Attributes" rows={3} value={attrs} onChange={(e) => { setAttrs(e.target.value); }} className={`mt-1 font-mono ${inputClass}`} />
      </label>
      <div className="flex gap-2">
        <button type="submit" className="mono-label rounded-md border border-line-strong px-3 py-1.5 text-fg">Done</button>
        <button type="button" onClick={onCancel} className="mono-label px-3 py-1.5 text-muted hover:text-fg">Cancel</button>
      </div>
    </form>
  );
}

const EMPTY: ManualResource = { name: "", type: "device", zone: null, depends_on: [], attributes: {} };

export function InventoryPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const { current, name: sourceName } = inventorySource(settings);
  const [rows, setRows] = useState<ManualResource[]>(current?.resources ?? []);
  const [editing, setEditing] = useState<number | null>(null);
  const [filter, setFilter] = useState("");
  const [csv, setCsv] = useState("");
  const [csvErrors, setCsvErrors] = useState<string[]>([]);
  const save = useSave(api.setSources);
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

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const others: SourceConfig[] = settings.sources.filter((s) => s !== current);
    const mine: ManualSource = { kind: "manual", name: sourceName, zone: current?.zone ?? null, resources: rows };
    save.mutate(rows.length ? [...others, mine] : others, { onSuccess: () => onSaved?.() });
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
        <div className="mt-4">
          <ResourceEditor
            key={editing}
            value={rows[editing] ?? EMPTY}
            localNames={rows.map((r) => r.name)}
            external={external}
            onCancel={() => { setEditing(null); }}
            onDone={(r) => {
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
