import type { History } from "../api/client";

/** "99.8 %", or a dash without known time. Rounded down, so any time down shows: only
 * a share of exactly 1 reads "100 %". */
export function percent(share: number | null | undefined): string {
  if (share === null || share === undefined) return "–";
  if (share >= 1) return "100 %";
  if (share <= 0) return "0 %";
  const value = share * 100;
  const digits = value >= 99 ? 2 : 1;
  const floored = Math.floor(value * 10 ** digits) / 10 ** digits;
  return `${floored.toFixed(digits)} %`;
}

/** "1 h 5 min", "40 s". */
export function duration(seconds: number): string {
  if (seconds < 60) return `${String(Math.round(seconds))} s`;
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h > 0 ? `${String(h)} h${m ? ` ${String(m)} min` : ""}` : `${String(m)} min`;
}

/** Time spent down in the day, not counting simulated time: for the strip's label. */
export function downTime(history: History): number {
  return history.day
    .filter((s) => s.status === "down" && !s.simulated)
    .reduce((sum, s) => sum + (new Date(s.end).getTime() - new Date(s.start).getTime()) / 1000, 0);
}

/** "down 12 min": how long a failing resource has been failing, from `now`. */
export function failingFor(status: string, since: string | null | undefined, now: Date = new Date()): string | null {
  if (!since || (status !== "down" && status !== "degraded")) return null;
  const seconds = Math.max(0, (now.getTime() - new Date(since).getTime()) / 1000);
  return `${status} ${duration(seconds)}`;
}
