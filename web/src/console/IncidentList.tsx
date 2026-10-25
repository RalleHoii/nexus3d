import { useState } from "react";

import type { Incident } from "../api/client";
import { useOpenIncidents, useResolvedIncidents } from "../api/queries";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeAgo } from "../ui/time";
import { SimBadge } from "./SimBadge";

export function IncidentList({ selectedId, onSelect }: {
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const open = useOpenIncidents().data ?? [];
  // What is over is a look back, loaded only when asked for (product review).
  const [past, setPast] = useState(false);
  const resolved = useResolvedIncidents(past);
  const incidents: Incident[] = past ? (resolved.data ?? []) : open;
  const tab = (active: boolean) =>
    `rounded px-1.5 py-0.5 ${active ? "bg-elev text-fg" : "text-faint hover:text-fg"}`;

  return (
    <section aria-label={past ? "Resolved incidents" : "Open incidents"} className="border-b border-line">
      <h2 className="mono-label flex items-center justify-between px-4 pb-1 pt-3 text-faint">
        <span className="flex items-center gap-1" role="group" aria-label="Incidents">
          <button type="button" aria-pressed={!past} className={tab(!past)} onClick={() => { setPast(false); }}>
            Open
          </button>
          <button type="button" aria-pressed={past} className={tab(past)} onClick={() => { setPast(true); }}>
            Resolved
          </button>
        </span>
        <span className="tabular-nums">{past ? "" : open.length}</span>
      </h2>
      {incidents.length === 0 ? (
        <p className="px-4 pb-3 text-sm text-muted">
          {past ? (resolved.isLoading ? "Loading…" : "Nothing resolved yet.") : "No open incidents."}
        </p>
      ) : (
        <ul className="pb-2">
          {incidents.map((incident) => (
            <li key={incident.id}>
              <button
                type="button"
                aria-current={incident.id === selectedId}
                data-incident-id={incident.id}
                onClick={() => {
                  onSelect(incident.id);
                }}
                className="grid w-full grid-cols-[auto_1fr] items-start gap-3 px-4 py-2 text-left hover:bg-elev aria-[current=true]:bg-elev aria-[current=true]:shadow-[inset_2px_0_0_var(--ember)]"
              >
                <StatusIcon status={incident.severity} className="mt-1" />
                <span className="min-w-0">
                  <span className="flex items-center gap-2">
                    <span className="truncate text-sm">{incident.title}</span>
                    {incident.simulated && <SimBadge />}
                  </span>
                  <time
                    dateTime={incident.opened_at}
                    title={localTime(incident.opened_at)}
                    className="mono-label block normal-case text-faint"
                  >
                    {incident.resolved_at ? `resolved ${timeAgo(incident.resolved_at)}` : `opened ${timeAgo(incident.opened_at)}`}
                  </time>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
