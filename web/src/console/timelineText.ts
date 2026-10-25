import type { TimelineEvent } from "../api/client";

/** Reads of a source failing and recovering: often many, rarely what one looks for. */
export const SYNC_KINDS: ReadonlySet<TimelineEvent["kind"]> = new Set(["sync_failed", "sync_recovered"]);

function dayKey(at: Date, timeZone?: string): string {
  return at.toLocaleDateString("en-CA", { timeZone }); // YYYY-MM-DD
}

/** "Today", "Yesterday" or "Mon, 23 Oct" in the given time zone. */
export function dayLabel(iso: string, now: Date, timeZone?: string): string {
  const at = new Date(iso);
  const key = dayKey(at, timeZone);
  if (key === dayKey(now, timeZone)) return "Today";
  if (key === dayKey(new Date(now.getTime() - 86_400_000), timeZone)) return "Yesterday";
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
