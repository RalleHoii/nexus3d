import type { History } from "../api/client";

/** "99.8 %", or a dash without known time. */
export function percent(share: number | null | undefined): string {
  if (share === null || share === undefined) return "–";
  const value = share * 100;
  return `${value >= 99.95 || value === 0 ? value.toFixed(0) : value.toFixed(value >= 99 ? 2 : 1)} %`;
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
