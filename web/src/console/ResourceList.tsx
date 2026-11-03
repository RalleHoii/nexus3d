import { useMemo, useState } from "react";

import type { Relation, Resource } from "../api/client";
import { composeProject, type Hierarchy, hierarchy } from "../topology/hierarchy";
import { SHARED_ZONE } from "../topology/layout";
import { TYPE_LABEL } from "../topology/vocabulary";
import { menuPoint } from "../ui/point";
import { StatusIcon } from "../ui/StatusIcon";
import { failingFor } from "./historyText";
import { useNow } from "../ui/useNow";
import { useNames } from "../topology/names";

const FAILING = new Set(["down", "degraded"]);

interface Row {
  resource: Resource;
  depth: number;
  /** How many run on it (in the list as filtered). */
  inside: number;
  expanded: boolean;
  /** Failing among what is folded away. */
  failingInside: number;
}

/** The list as a tree (homelab test 2026-11-03): node, guest, container. In the order
 * given (most urgent first), a branch by its most urgent member; the first level and
 * the way to the selection or to a failure are open, the rest folded until opened. */
function treeRows(
  resources: readonly Resource[],
  tree: Hierarchy,
  selectedId: string | null,
  toggled: ReadonlyMap<string, boolean>,
): Row[] {
  const byId = new Map(resources.map((r) => [r.id, r]));
  const index = new Map(resources.map((r, i) => [r.id, i]));
  const rank = new Map<string, number>();
  const failing = new Map<string, number>();
  const visit = (id: string): [number, number] => {
    const kids = tree.children.get(id) ?? [];
    let best = index.get(id) ?? Number.MAX_SAFE_INTEGER;
    let bad = 0;
    for (const kid of kids) {
      const [r, f] = visit(kid);
      best = Math.min(best, r);
      bad += f + (FAILING.has(byId.get(kid)?.status ?? "") ? 1 : 0);
    }
    rank.set(id, best);
    failing.set(id, bad);
    return [best, bad];
  };
  const roots = resources.filter((r) => !tree.parent.has(r.id));
  for (const r of roots) visit(r.id);
  const byRank = (a: string, b: string) => (rank.get(a) ?? 0) - (rank.get(b) ?? 0);
  const open = new Set<string>();
  for (let at = selectedId ? tree.parent.get(selectedId) : undefined; at !== undefined; at = tree.parent.get(at)) open.add(at);
  const rows: Row[] = [];
  const emit = (id: string, depth: number) => {
    const resource = byId.get(id);
    if (!resource) return;
    const kids = [...(tree.children.get(id) ?? [])].sort(byRank);
    const expanded = kids.length > 0 && (toggled.get(id) ?? (depth === 0 || open.has(id) || (failing.get(id) ?? 0) > 0));
    rows.push({ resource, depth, inside: kids.length, expanded, failingInside: expanded ? 0 : (failing.get(id) ?? 0) });
    if (expanded) for (const kid of kids) emit(kid, depth + 1);
  };
  for (const id of roots.map((r) => r.id).sort(byRank)) emit(id, 0);
  return rows;
}

export function ResourceList({ resources, relations = [], selectedId, onSelect, onMenu, wide = false, empty }: {
  resources: readonly Resource[];
  /** What runs on what: with it, the list is a tree that folds. */
  relations?: readonly Relation[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Right click, the context menu key or the "⋯" button. */
  onMenu?: (id: string, at: { x: number; y: number }) => void;
  wide?: boolean;
  /** Shown when nothing matches, e.g. how to add the first resource. */
  empty?: React.ReactNode;
}) {
  const now = useNow();
  const names = useNames();
  const tree = useMemo(() => hierarchy(resources, relations), [resources, relations]);
  const [toggled, setToggled] = useState<ReadonlyMap<string, boolean>>(new Map());
  const nested = tree.parent.size > 0;
  const rows = useMemo(
    () =>
      nested
        ? treeRows(resources, tree, selectedId, toggled)
        : resources.map((resource) => ({ resource, depth: 0, inside: 0, expanded: false, failingInside: 0 })),
    [nested, resources, tree, selectedId, toggled],
  );
  if (resources.length === 0) {
    return <div className="p-4 text-sm text-muted">{empty ?? "No resources match the filters."}</div>;
  }
  return (
    <ul aria-label="Resources" className="divide-y divide-line">
      {rows.map(({ resource: r, depth, inside, expanded, failingInside }) => (
        <li key={r.id} className="group relative">
          {inside > 0 ? (
            <button
              type="button"
              aria-expanded={expanded}
              aria-label={`${expanded ? "Fold" : "Open"} ${r.name}`}
              onClick={() => {
                setToggled((was) => new Map(was).set(r.id, !expanded));
              }}
              style={{ left: `${String(0.25 + depth)}rem` }}
              className="absolute top-1/2 z-10 -translate-y-1/2 rounded px-1 text-faint hover:bg-raised hover:text-fg"
            >
              <span aria-hidden>{expanded ? "▾" : "▸"}</span>
            </button>
          ) : null}
          <button
            type="button"
            aria-current={r.id === selectedId}
            data-resource-id={r.id}
            onClick={() => {
              onSelect(r.id);
            }}
            onContextMenu={(event) => {
              if (!onMenu) return;
              event.preventDefault();
              onMenu(r.id, menuPoint(event));
            }}
            style={nested ? { paddingLeft: `${String(1.5 + depth)}rem` } : undefined}
            className="grid w-full grid-cols-[auto_1fr_auto] items-center gap-3 py-2 pl-4 pr-10 text-left hover:bg-elev aria-[current=true]:bg-elev aria-[current=true]:shadow-[inset_2px_0_0_var(--ember)]"
          >
            <StatusIcon status={r.status} />
            <span className="min-w-0">
              <span className="block truncate text-sm">{names.shown(r)}</span>{" "}
              <span className="mono-label block truncate text-faint">
                {TYPE_LABEL[r.type]}
                {composeProject(r) ? <> · {composeProject(r)}</> : null}
                {wide && <> · {r.zone ?? SHARED_ZONE}</>}
                {inside > 0 && !expanded ? <> · {String(inside)} on it</> : null}
                {failingInside > 0 ? (
                  <span className="text-degraded"> · {String(failingInside)} failing on it</span>
                ) : null}
              </span>
            </span>
            {r.stale && <span className="mono-label text-unknown">stale</span>}
            {failingFor(r.status, r.failing_since, now) ? (
              <span className={`mono-label ${r.status === "down" ? "text-down" : "text-degraded"}`}>
                {failingFor(r.status, r.failing_since, now)}
              </span>
            ) : null}
            {r.flapping && (
              <span className="mono-label text-degraded" title="Its status changed more than four times in the last 30 minutes.">
                flapping
              </span>
            )}
          </button>
          {onMenu ? (
            <button
              type="button"
              aria-label={`Actions for ${r.name}`}
              aria-haspopup="menu"
              onClick={(event) => {
                const rect = event.currentTarget.getBoundingClientRect();
                onMenu(r.id, { x: rect.right - 8, y: rect.bottom + 4 });
              }}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-muted opacity-0 hover:bg-raised hover:text-fg focus:opacity-100 group-hover:opacity-100 group-has-[[aria-current=true]]:opacity-100"
            >
              ⋯
            </button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
