import type { TimelineEvent } from "../api/client";

/** Reads of a source failing and recovering: often many, rarely what one looks for. */
export const SYNC_KINDS: ReadonlySet<TimelineEvent["kind"]> = new Set(["sync_failed", "sync_recovered"]);

function dayKey(at: Date, timeZone?: string): string {
  return at.toLocaleDateString("en-CA", { timeZone }); // YYYY-MM-DD
}

/** The calendar day before a YYYY-MM-DD key (not 24 hours back: days around a change
 * of daylight saving time have 23 or 25). */
function previousDay(key: string): string {
  const [y, m, d] = key.split("-").map(Number) as [number, number, number];
  return new Date(Date.UTC(y, m - 1, d - 1)).toISOString().slice(0, 10);
}

/** "Today", "Yesterday" or "Mon, 23 Oct" in the given time zone. */
export function dayLabel(iso: string, now: Date, timeZone?: string): string {
  const at = new Date(iso);
  const key = dayKey(at, timeZone);
  if (key === dayKey(now, timeZone)) return "Today";
  if (key === previousDay(dayKey(now, timeZone))) return "Yesterday";
  return at.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", timeZone });
}

/** The live newest page and the older pages loaded, newest first, each event once. */
export function merged(newest: readonly TimelineEvent[], older: readonly TimelineEvent[]): TimelineEvent[] {
  const seen = new Set<string>();
  const out: TimelineEvent[] = [];
  for (const event of [...newest, ...older]) {
    if (seen.has(event.id)) continue;
    seen.add(event.id);
    out.push(event);
  }
  return out;
}

/** Kinds whose events of one moment are shown as one row when there are several. */
const GROUPED: ReadonlySet<TimelineEvent["kind"]> = new Set(["status_changed", ...SYNC_KINDS]);
const GROUP_SECONDS = 60;
const GROUP_MIN = 3;

export type TimelineItem =
  | { kind: "event"; event: TimelineEvent }
  | { kind: "group"; id: string; events: TimelineEvent[] };

/** Several status changes (or source reads) of the same moment, e.g. what one outage
 * changed at once, become one row that opens (homelab test 2026-11-03). */
export function grouped(events: readonly TimelineEvent[]): TimelineItem[] {
  const out: TimelineItem[] = [];
  let run: TimelineEvent[] = [];
  const flush = () => {
    const last = run[run.length - 1];
    // Named by its oldest event: newer ones joining keep it open.
    if (last && run.length >= GROUP_MIN) out.push({ kind: "group", id: `group-${last.id}`, events: run });
    else for (const event of run) out.push({ kind: "event", event });
    run = [];
  };
  for (const event of events) {
    const first = run[0];
    const together =
      first !== undefined &&
      event.kind === first.kind &&
      Math.abs(Date.parse(event.at) - Date.parse(first.at)) <= GROUP_SECONDS * 1000;
    if (!together) flush();
    if (GROUPED.has(event.kind)) run.push(event);
    else out.push({ kind: "event", event });
  }
  flush();
  return out;
}
