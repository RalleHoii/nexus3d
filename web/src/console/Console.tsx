import { lazy, Suspense, useMemo, useState } from "react";

import type { Resource, Status } from "../api/client";
import { useIncident, useTopology } from "../api/queries";
import { useEventStream } from "../api/stream";
import { type Filters, isFiltering, matches, NO_FILTERS } from "../topology/filters";
import { supportsWebGL } from "../scene/webgl";
import { DetailPanel } from "./DetailPanel";
import { FilterBar } from "./FilterBar";
import { Header } from "./Header";
import { IncidentList } from "./IncidentList";
import { IncidentPanel } from "./IncidentPanel";
import { ResourceList } from "./ResourceList";
import { SimulationBanner } from "./Simulation";
import { Timeline } from "./Timeline";

const TopologyScene = lazy(() => import("../scene/TopologyScene"));

const SEVERITY: Record<Status, number> = { down: 0, degraded: 1, unknown: 2, healthy: 3 };

function byAttention(a: Resource, b: Resource): number {
  return SEVERITY[a.status] - SEVERITY[b.status] || a.name.localeCompare(b.name);
}

/** Return focus after closing a panel; fall back to the main region if the
 * element is gone (e.g. the incident resolved and left the list). */
function focusElement(selector: string) {
  const target = document.querySelector<HTMLElement>(selector) ?? document.querySelector("main");
  target?.focus();
}

type Selection = { kind: "resource"; id: string } | { kind: "incident"; id: string } | null;

export function Console() {
  useEventStream();
  const query = useTopology();
  const topology = query.data;
  const canRender3d = useMemo(() => supportsWebGL(), []);
  const [view, setView] = useState<"3d" | "list">(canRender3d ? "3d" : "list");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [selection, setSelection] = useState<Selection>(null);
  const [fitToken, setFitToken] = useState(0);

  const resources = useMemo(() => topology?.resources ?? [], [topology]);
  const byId = useMemo(() => new Map(resources.map((r) => [r.id, r])), [resources]);
  const visible = useMemo(
    () => resources.filter((r) => matches(r, filters)).sort(byAttention),
    [resources, filters],
  );
  const visibleIds = useMemo(() => new Set(visible.map((r) => r.id)), [visible]);
  const presentTypes = useMemo(() => new Set(resources.map((r) => r.type)), [resources]);
  const counts = useMemo(() => {
    const c: Record<Status, number> = { healthy: 0, degraded: 0, down: 0, unknown: 0 };
    for (const r of resources) c[r.status] += 1;
    return c;
  }, [resources]);

  // A resource that disappears on refresh drops the selection for good, so the
  // panel does not reopen by itself if it comes back later.
  if (selection?.kind === "resource" && topology && !byId.has(selection.id)) setSelection(null);
  const selectedResource =
    selection?.kind === "resource" && byId.has(selection.id) ? selection.id : null;
  const selectedIncident = selection?.kind === "incident" ? selection.id : null;

  // A focused incident highlights its failing members and what depends on them.
  const incident = useIncident(selectedIncident);
  const focusIds = useMemo(() => {
    const data = incident.data;
    if (!data || data.id !== selectedIncident) return null;
    return new Set([...data.members.map((m) => m.resource_id), ...data.impacted_ids]);
  }, [incident.data, selectedIncident]);

  const selectResource = (id: string) => {
    setSelection({ kind: "resource", id });
  };
  const selectIncident = (id: string) => {
    setSelection({ kind: "incident", id });
  };
  const show3d = view === "3d" && canRender3d;

  return (
    <div className="flex h-svh flex-col">
      <Header view={show3d ? "3d" : "list"} onView={setView} canRender3d={canRender3d} />
      <SimulationBanner />
      {!canRender3d && (
        <p role="status" className="border-b border-line bg-raised px-4 py-2 text-sm text-muted">
          3D topology unavailable: this browser has no WebGL. The list view shows the same data.
        </p>
      )}
      {topology?.truncated && (
        <p role="alert" className="border-b border-line bg-raised px-4 py-2 text-sm text-degraded">
          The inventory is larger than the display limit. Only the first{" "}
          {String(resources.length)} resources and the relations between them are shown.
        </p>
      )}
      <main tabIndex={-1} className="flex min-h-0 flex-1 focus:outline-none">
        <section
          aria-label="Inventory"
          className={`flex shrink-0 flex-col border-r border-line ${show3d ? "w-[320px]" : "w-full max-w-xl"}`}
        >
          <IncidentList selectedId={selectedIncident} onSelect={selectIncident} />
          <FilterBar
            filters={filters}
            onChange={setFilters}
            presentTypes={presentTypes}
            counts={counts}
          />
          <p className="mono-label px-4 py-2 text-faint">
            {isFiltering(filters)
              ? `${String(visible.length)} of ${String(resources.length)} resources`
              : `${String(resources.length)} resources`}
          </p>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {topology ? (
              <ResourceList
                resources={visible}
                selectedId={selectedResource}
                onSelect={selectResource}
                wide={!show3d}
              />
            ) : (
              <p className="p-4 text-sm text-muted">
                {query.isError ? "Could not load the topology." : "Loading topology…"}
              </p>
            )}
          </div>
        </section>
        <div className="flex min-w-0 flex-1 flex-col">
          {show3d && (
            <section className="relative min-h-0 flex-1" aria-label="Topology">
              {topology && (
                <Suspense fallback={<p className="p-4 text-sm text-muted">Loading 3D view…</p>}>
                  <TopologyScene
                    topology={topology}
                    visibleIds={visibleIds}
                    selectedId={selectedResource}
                    onSelect={(id) => {
                      setSelection(id === null ? null : { kind: "resource", id });
                    }}
                    fitToken={fitToken}
                    focusIds={focusIds}
                  />
                </Suspense>
              )}
              <button
                type="button"
                onClick={() => {
                  setFitToken((n) => n + 1);
                }}
                className="mono-label absolute bottom-4 right-4 rounded-md border border-line bg-raised px-3 py-1.5 text-muted hover:border-line-strong hover:text-fg"
              >
                Fit view
              </button>
            </section>
          )}
          <Timeline
            onSelectResource={selectResource}
            onSelectIncident={selectIncident}
            className={show3d ? "h-44 shrink-0 border-t border-line" : "min-h-0 flex-1"}
          />
        </div>
        {selectedResource && (
          <DetailPanel
            resourceId={selectedResource}
            byId={byId}
            onSelect={selectResource}
            onClose={() => {
              setSelection(null);
              focusElement(`[data-resource-id="${CSS.escape(selectedResource)}"]`);
            }}
          />
        )}
        {selectedIncident && (
          <IncidentPanel
            incidentId={selectedIncident}
            byId={byId}
            onSelectResource={selectResource}
            onClose={() => {
              setSelection(null);
              focusElement(`[data-incident-id="${CSS.escape(selectedIncident)}"]`);
            }}
          />
        )}
      </main>
    </div>
  );
}
