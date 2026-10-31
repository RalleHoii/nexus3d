import { type ReactNode, useMemo, useRef, useState } from "react";

import type { Resource, Source } from "../api/client";
import type { ResourceActions } from "../manage/useResourceActions";
import { errorText, inputClass } from "../settings/save";
import { SHARED_ZONE } from "../topology/layout";
import { TYPE_LABEL } from "../topology/vocabulary";
import { menuPoint } from "../ui/point";
import { type SortKey, sortResources } from "./sortResources";
import { StatusIcon } from "../ui/StatusIcon";
import { download } from "../ui/download";
import { resourcesCsv } from "./csv";
import { failingFor } from "./historyText";
import { useNow } from "../ui/useNow";
import { useNames } from "../topology/names";

const COLUMNS: { key: SortKey; label: string }[] = [
  { key: "status", label: "Status" },
  { key: "name", label: "Name" },
  { key: "type", label: "Type" },
  { key: "zone", label: "Zone" },
  { key: "source", label: "Source" },
  { key: "tags", label: "Tags" },
];

function BulkBar({ selected, actions, zones, onDone }: {
  selected: readonly Resource[];
  actions: ResourceActions;
  zones: string[];
  onDone: (keep: boolean) => void;
}) {
  const [zone, setZone] = useState("");
  const [tag, setTag] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const locked = selected.filter((r) => !actions.managed(r).handle).length;
  const run = (change: Parameters<ResourceActions["bulk"]>[1]) => {
    setBusy(true);
    setError(null);
    actions.bulk(selected, change).then(
      () => {
        setBusy(false);
        onDone(change.action !== "delete");
      },
      (e: unknown) => {
        setBusy(false);
        setError(e);
      },
    );
  };
  const button = "mono-label whitespace-nowrap rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";
  return (
    <div role="toolbar" aria-label="Bulk actions" className="space-y-2 border-b border-line bg-raised px-4 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-fg">{selected.length} selected</span>
        <form
          className="flex items-center gap-1"
          onSubmit={(event) => {
            event.preventDefault();
            run({ action: "zone", zone: zone.trim() || null });
          }}
        >
          <input
            aria-label="Move to zone"
            list="bulk-zones"
            value={zone}
            maxLength={100}
            placeholder="zone"
            onChange={(e) => {
              setZone(e.target.value);
            }}
            className={`${inputClass} !w-36 !py-1`}
          />
          <datalist id="bulk-zones">
            {zones.map((z) => (
              <option key={z} value={z} />
            ))}
          </datalist>
          <button type="submit" disabled={busy} className={button}>
            Move
          </button>
        </form>
        <form
          className="flex items-center gap-1"
          onSubmit={(event) => {
            event.preventDefault();
            if (tag.trim()) run({ action: "tag", tag: tag.trim().toLowerCase() });
          }}
        >
          <input
            aria-label="Tag"
            value={tag}
            maxLength={40}
            placeholder="tag"
            onChange={(e) => {
              setTag(e.target.value);
            }}
            className={`${inputClass} !w-32 !py-1`}
          />
          <button type="submit" disabled={busy || !tag.trim()} className={button}>
            Add tag
          </button>
          <button
            type="button"
            disabled={busy || !tag.trim()}
            onClick={() => {
              run({ action: "untag", tag: tag.trim().toLowerCase() });
            }}
            className={button}
          >
            Remove tag
          </button>
        </form>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            run({ action: "delete" });
          }}
          className={`${button} hover:text-down`}
        >
          Delete
        </button>
        <button
          type="button"
          onClick={() => {
            onDone(false);
          }}
          className="mono-label px-2 py-1 text-faint hover:text-fg"
        >
          Clear selection
        </button>
      </div>
      {locked ? (
        <p className="text-xs text-faint">
          {locked} of them {locked === 1 ? "is" : "are"} discovered or fixed by the server: left as {locked === 1 ? "it is" : "they are"}.
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The inventory as a table (list view): sortable columns, several rows selected with
 * the checkboxes (Shift for a range, Ctrl/⌘+A for all), bulk actions with Undo.
 */
export function InventoryTable({ resources, sourceById, selectedId, onSelect, onMenu, actions, zones, empty }: {
  resources: readonly Resource[];
  sourceById: ReadonlyMap<string, Source>;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onMenu: (id: string, at: { x: number; y: number }) => void;
  actions: ResourceActions;
  zones: string[];
  empty?: ReactNode;
}) {
  const names = useNames();
  const now = useNow();
  const [sort, setSort] = useState<{ key: SortKey; ascending: boolean }>({ key: "status", ascending: true });
  const [checked, setChecked] = useState<ReadonlySet<string>>(() => new Set());
  const anchor = useRef<string | null>(null);
  const sourceName = (r: Resource) => sourceById.get(r.source_id)?.name ?? "";
  const rows = useMemo(
    () => sortResources(resources, sort.key, sort.ascending, (r) => sourceById.get(r.source_id)?.name ?? ""),
    [resources, sort, sourceById],
  );
  // Rows that left (filtered out, deleted) leave the selection too.
  const present = new Set(rows.map((r) => r.id));
  const selection = [...checked].filter((id) => present.has(id));
  if (selection.length !== checked.size) setChecked(new Set(selection));
  const selected = rows.filter((r) => checked.has(r.id));
  const all = rows.length > 0 && selection.length === rows.length;

  const toggle = (id: string, range: boolean) => {
    const next = new Set(checked);
    const on = !next.has(id);
    const from = anchor.current ? rows.findIndex((r) => r.id === anchor.current) : -1;
    const to = rows.findIndex((r) => r.id === id);
    if (range && from >= 0 && to >= 0) {
      for (const r of rows.slice(Math.min(from, to), Math.max(from, to) + 1)) {
        if (on) next.add(r.id);
        else next.delete(r.id);
      }
    } else if (on) {
      next.add(id);
    } else {
      next.delete(id);
    }
    anchor.current = id;
    setChecked(next);
  };

  if (resources.length === 0) {
    return <div className="p-4 text-sm text-muted">{empty ?? "No resources match the filters."}</div>;
  }

  return (
    <div
      className="flex min-h-0 flex-1 flex-col"
      onKeyDown={(event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a" && !(event.target instanceof HTMLInputElement && event.target.type !== "checkbox")) {
          event.preventDefault();
          setChecked(new Set(rows.map((r) => r.id)));
        }
      }}
    >
      {selected.length ? (
        <BulkBar
          selected={selected}
          actions={actions}
          zones={zones}
          onDone={(keep) => {
            if (!keep) setChecked(new Set());
          }}
        />
      ) : (
        <div className="flex justify-end border-b border-line px-4 py-1">
          <button
            type="button"
            onClick={() => {
              download(resourcesCsv(rows, sourceName), "nexus3d-resources.csv", "text/csv");
            }}
            className="mono-label rounded-md border border-line px-2 py-0.5 text-muted hover:border-line-strong hover:text-fg"
          >
            Export CSV
          </button>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-auto">
        <table aria-label="Resources" className="w-full border-collapse text-sm">
          <thead className="sticky top-0 z-10 bg-bg">
            <tr className="border-b border-line">
              <th scope="col" className="w-10 px-4 py-2 text-left">
                <input
                  type="checkbox"
                  aria-label="Select all"
                  checked={all}
                  ref={(el) => {
                    if (el) el.indeterminate = selection.length > 0 && !all;
                  }}
                  onChange={() => {
                    setChecked(all ? new Set() : new Set(rows.map((r) => r.id)));
                  }}
                  className="accent-[var(--ember)]"
                />
              </th>
              {COLUMNS.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={sort.key === c.key ? (sort.ascending ? "ascending" : "descending") : "none"}
                  className="px-2 py-2 text-left font-normal"
                >
                  <button
                    type="button"
                    onClick={() => {
                      setSort(sort.key === c.key ? { key: c.key, ascending: !sort.ascending } : { key: c.key, ascending: true });
                    }}
                    className="mono-label text-faint hover:text-fg"
                  >
                    {c.label}
                    <span aria-hidden className="ml-1 inline-block w-2">
                      {sort.key === c.key ? (sort.ascending ? "↑" : "↓") : ""}
                    </span>
                  </button>
                </th>
              ))}
              <th scope="col" className="w-10">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.id}
                data-checked={checked.has(r.id)}
                onContextMenu={(event) => {
                  event.preventDefault();
                  onMenu(r.id, menuPoint(event));
                }}
                className="group border-b border-line hover:bg-elev data-[checked=true]:bg-ember/5"
              >
                <td className="px-4 py-1.5">
                  <input
                    type="checkbox"
                    aria-label={`Select ${r.name}`}
                    checked={checked.has(r.id)}
                    onChange={() => undefined}
                    onClick={(event) => {
                      toggle(r.id, event.shiftKey);
                    }}
                    className="accent-[var(--ember)]"
                  />
                </td>
                <td className="px-2 py-1.5">
                  <span className="flex items-center gap-1.5">
                    <StatusIcon status={r.status} />
                    {r.stale ? <span className="mono-label text-unknown">stale</span> : null}
                    {failingFor(r.status, r.failing_since, now) ? (
                      <span className={`mono-label ${r.status === "down" ? "text-down" : "text-degraded"}`}>
                        {failingFor(r.status, r.failing_since, now)}
                      </span>
                    ) : null}
                    {r.flapping ? (
                      <span className="mono-label text-degraded" title="Its status changed more than four times in the last 30 minutes.">
                        flapping
                      </span>
                    ) : null}
                  </span>
                </td>
                <td className="max-w-[16rem] px-2 py-1.5">
                  <button
                    type="button"
                    data-resource-id={r.id}
                    aria-current={r.id === selectedId}
                    onClick={() => {
                      onSelect(r.id);
                    }}
                    className="block max-w-full truncate text-left hover:text-ember aria-[current=true]:text-ember"
                  >
                    {names.shown(r)}
                  </button>
                </td>
                <td className="px-2 py-1.5 text-muted">{TYPE_LABEL[r.type]}</td>
                <td className="max-w-[12rem] px-2 py-1.5 text-muted">
                  <span className="block truncate" title={r.zone ?? SHARED_ZONE}>
                    {r.zone ?? SHARED_ZONE}
                  </span>
                </td>
                <td className="max-w-[10rem] px-2 py-1.5 font-mono text-xs text-faint">
                  <span className="block truncate" title={sourceName(r)}>
                    {sourceName(r)}
                  </span>
                </td>
                <td className="px-2 py-1.5">
                  <span className="flex flex-wrap gap-1">
                    {(r.tags ?? []).map((t) => (
                      <span key={t} className="mono-label rounded border border-line px-1.5 text-muted">
                        {t}
                      </span>
                    ))}
                  </span>
                </td>
                <td className="pr-2">
                  <button
                    type="button"
                    aria-label={`Actions for ${r.name}`}
                    aria-haspopup="menu"
                    onClick={(event) => {
                      const rect = event.currentTarget.getBoundingClientRect();
                      onMenu(r.id, { x: rect.right - 8, y: rect.bottom + 4 });
                    }}
                    className="rounded px-1.5 py-0.5 text-muted opacity-0 hover:bg-raised hover:text-fg focus:opacity-100 group-hover:opacity-100"
                  >
                    ⋯
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
