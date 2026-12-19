import { useState } from "react";

import { api, type Status, type TimelineEvent } from "../api/client";
import { useEvents } from "../api/queries";
import { recall, remember } from "../ui/remember";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeOfDay } from "../ui/time";
import { describeEvent } from "./describeEvent";
import { dayLabel, grouped, merged, SYNC_KINDS, type TimelineItem } from "./timelineText";
import { SimBadge } from "./SimBadge";

const ROW = "grid w-full grid-cols-[4.5rem_1rem_1fr] items-center gap-2 px-4 py-1.5 text-left text-sm";
const RANK: Record<Status, number> = { none: 0, healthy: 1, misconfigured: 2, unknown: 3, degraded: 4, down: 5 };

function groupText(events: readonly TimelineEvent[]): string {
  const first = events[0];
  const count = String(events.length);
  if (first?.kind === "sync_failed") return `Sync failed: ${count} sources`;
  if (first?.kind === "sync_recovered") return `Sync recovered: ${count} sources`;
  const names = events.slice(0, 3).map((e) => e.resource_name ?? "removed resource");
  const more = events.length > 3 ? ", …" : "";
  return `${count} status changes: ${names.join(", ")}${more}`;
}

function worst(events: readonly TimelineEvent[]): Status | null {
  let out: Status | null = null;
  for (const e of events) if (e.to_status && (out === null || RANK[e.to_status] > RANK[out])) out = e.to_status;
  return out;
}

function Row({ event, onSelectResource, onSelectIncident, timeZone, inner = false }: {
  event: TimelineEvent;
  onSelectResource: (id: string) => void;
  onSelectIncident?: (id: string) => void;
  timeZone?: string;
  inner?: boolean;
}) {
  const { incident_id: incidentId, resource_id: resourceId } = event;
  const target =
    incidentId && onSelectIncident
      ? () => {
          onSelectIncident(incidentId);
        }
      : resourceId
        ? () => {
            onSelectResource(resourceId);
          }
        : undefined;
  const content = (
    <>
      <time dateTime={event.at} title={localTime(event.at)} className="font-mono text-xs tabular-nums text-faint">
        {timeOfDay(event.at, timeZone)}
      </time>
      <span className="flex h-4 items-center">
        {event.to_status ? (
          <StatusIcon status={event.to_status} />
        ) : (
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-faint" />
        )}
      </span>
      <span className="flex min-w-0 items-center gap-2">
        <span className="truncate">{describeEvent(event)}</span>
        {event.simulated && <SimBadge />}
      </span>
    </>
  );
  const className = inner ? `${ROW} pl-8` : ROW;
  return target ? (
    <button type="button" onClick={target} className={`${className} hover:bg-elev`}>
      {content}
    </button>
  ) : (
    <div className={className}>{content}</div>
  );
}

export function TimelineList({ events, onSelectResource, onSelectIncident, timeZone }: {
  events: readonly TimelineEvent[];
  onSelectResource: (id: string) => void;
  /** Without it, incident events link to their resource (or nothing). */
  onSelectIncident?: (id: string) => void;
  timeZone?: string;
}) {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  if (events.length === 0) return <p className="px-4 py-2 text-sm text-muted">No events yet.</p>;
  const now = new Date();
  const items = grouped(events);
  const at = (item: TimelineItem) => (item.kind === "event" ? item.event.at : (item.events[0]?.at ?? ""));
  const toggle = (id: string) => {
    setOpen((was) => {
      const next = new Set(was);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };
  const rowProps = { onSelectResource, onSelectIncident, timeZone };
  return (
    <ol aria-label="Events" className="divide-y divide-line">
      {items.map((item, index) => {
        // A line between the days, so "14:02" is never read as today's when it was not.
        const day = dayLabel(at(item), now, timeZone);
        const previous = index > 0 ? items[index - 1] : undefined;
        const newDay = previous === undefined || dayLabel(at(previous), now, timeZone) !== day;
        const label = newDay ? <p className="mono-label bg-bg px-4 pb-1 pt-2 text-faint">{day}</p> : null;
        if (item.kind === "event") {
          return (
            <li key={item.event.id}>
              {label}
              <Row event={item.event} {...rowProps} />
            </li>
          );
        }
        const first = item.events[0];
        const expanded = open.has(item.id);
        const status = worst(item.events);
        return (
          <li key={item.id}>
            {label}
            <button
              type="button"
              aria-expanded={expanded}
              onClick={() => {
                toggle(item.id);
              }}
              className={`${ROW} hover:bg-elev`}
            >
              <time dateTime={first?.at} title={first ? localTime(first.at) : undefined} className="font-mono text-xs tabular-nums text-faint">
                {first ? timeOfDay(first.at, timeZone) : ""}
              </time>
              <span className="flex h-4 items-center">
                {status ? <StatusIcon status={status} /> : <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-faint" />}
              </span>
              <span className="flex min-w-0 items-center gap-2">
                <span aria-hidden className="text-faint">{expanded ? "▾" : "▸"}</span>
                <span className="truncate">{groupText(item.events)}</span>
                {item.events.some((e) => e.simulated) && <SimBadge />}
              </span>
            </button>
            {expanded ? (
              <ol aria-label="Changes at once" className="divide-y divide-line border-t border-line">
                {item.events.map((event) => (
                  <li key={event.id}>
                    <Row event={event} inner {...rowProps} />
                  </li>
                ))}
              </ol>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

export function Timeline({ onSelectResource, onSelectIncident, className = "" }: {
  onSelectResource: (id: string) => void;
  onSelectIncident: (id: string) => void;
  className?: string;
}) {
  const { data, isError } = useEvents();
  const [syncs, setSyncs] = useState(() => recall("timeline-syncs") !== "hidden");
  // Older pages stay as loaded; the newest page refreshes live above them.
  const [older, setOlder] = useState<{ items: TimelineEvent[]; cursor: string | null } | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const all = data ? merged(data.items, older?.items ?? []) : [];
  const shown = syncs ? all : all.filter((e) => !SYNC_KINDS.has(e.kind));
  const cursor = older ? older.cursor : (data?.next_cursor ?? null);
  const loadOlder = () => {
    if (!cursor) return;
    setLoading(true);
    setFailed(false);
    api.olderEvents(cursor).then(
      (page) => {
        // The first time, the live page as it is now is kept too: new events push the
        // live page on, and what falls off it must not fall between the two.
        const kept = older?.items ?? data?.items ?? [];
        setOlder({ items: [...kept, ...page.items], cursor: page.next_cursor });
        setLoading(false);
      },
      () => {
        setFailed(true);
        setLoading(false);
      },
    );
  };
  return (
    <section aria-label="Timeline" className={`flex min-h-0 flex-col bg-raised ${className}`}>
      <h2 className="mono-label flex items-center justify-between border-b border-line px-4 py-2 text-faint">
        Timeline
        <label className="flex items-center gap-1.5 normal-case">
          <input
            type="checkbox"
            checked={syncs}
            onChange={(e) => {
              setSyncs(e.target.checked);
              remember("timeline-syncs", e.target.checked ? null : "hidden");
            }}
            className="accent-[var(--ember)]"
          />
          Source reads
        </label>
      </h2>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {data ? (
          <>
            <TimelineList
              events={shown}
              onSelectResource={onSelectResource}
              onSelectIncident={onSelectIncident}
            />
            {cursor ? (
              <div className="px-4 py-2">
                <button
                  type="button"
                  disabled={loading}
                  onClick={loadOlder}
                  className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40"
                >
                  {loading ? "Loading…" : "Load older"}
                </button>
                {failed ? <span className="ml-2 text-sm text-down">Could not load older events.</span> : null}
              </div>
            ) : null}
          </>
        ) : (
          <p className="px-4 py-2 text-sm text-muted">
            {isError ? "Could not load events." : "Loading…"}
          </p>
        )}
      </div>
    </section>
  );
}
