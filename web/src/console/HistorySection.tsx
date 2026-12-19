import { useMemo, useState } from "react";

import type { History, Status } from "../api/client";
import { useHistory } from "../api/queries";
import { STATUS_LABEL } from "../topology/vocabulary";
import { timeOfDay } from "../ui/time";
import { downTime, duration, percent } from "./historyText";
import { Section } from "./Section";

const STATUS_BG = {
  healthy: "bg-healthy",
  degraded: "bg-degraded",
  down: "bg-down",
  unknown: "bg-unknown/50",
  none: "bg-line",
  misconfigured: "bg-line",
} as const satisfies Record<Status, string>;

const DAY_MS = 24 * 3600 * 1000;

/** The day's statuses as one strip over the full 24 hours (unknown before the first
 * known status), each part as wide as it lasted. */
function Strip({ history }: { history: History }) {
  const spans = history.day;
  if (spans.length === 0) return <p className="text-xs text-muted">No status known in the last 24 hours.</p>;
  const end = new Date(spans[spans.length - 1]?.end ?? 0).getTime();
  const start = end - DAY_MS;
  const down = downTime(history);
  return (
    <figure>
      <div
        className="relative h-3 w-full overflow-hidden rounded bg-line/40"
        role="img"
        aria-label={`Statuses over the last 24 hours: ${down > 0 ? `down for ${duration(down)}` : "never down"}`}
      >
        {spans.map((s) => {
          const from = Math.max(new Date(s.start).getTime(), start);
          const left = ((from - start) / DAY_MS) * 100;
          const width = ((new Date(s.end).getTime() - from) / DAY_MS) * 100;
          return (
            <span
              key={s.start}
              title={`${STATUS_LABEL[s.status]}${s.simulated ? " (simulated)" : ""}: ${timeOfDay(s.start)} – ${timeOfDay(s.end)}`}
              className={`${STATUS_BG[s.status]} ${s.simulated ? "opacity-50" : ""} absolute inset-y-0`}
              style={{ left: `${String(left)}%`, width: `${String(width)}%` }}
            />
          );
        })}
      </div>
      <figcaption className="mono-label mt-1 flex justify-between normal-case text-faint">
        <span>24 h ago</span>
        <span>{down > 0 ? `down ${duration(down)}` : "never down"}</span>
        <span>now</span>
      </figcaption>
    </figure>
  );
}

const W = 280;
const H = 56;
const STEP_MS = 5 * 60 * 1000;

/** The points in stretches; a step missing (agent away) starts a new one. */
function segments<T extends { at: string }>(points: T[]): T[][] {
  const out: T[][] = [];
  let last = -Infinity;
  for (const p of points) {
    const t = new Date(p.at).getTime();
    if (t - last > STEP_MS * 1.5 || out.length === 0) out.push([]);
    out[out.length - 1]?.push(p);
    last = t;
  }
  return out;
}

/** CPU over the day: one line, the value under the pointer, a table for reading. */
function CpuLine({ history }: { history: History }) {
  const points = useMemo(() => history.load.filter((p) => p.cpu !== null), [history.load]);
  const [at, setAt] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  if (points.length === 0) return null;
  if (points.length === 1) {
    const only = points[0];
    return (
      <p className="mono-label mt-3 normal-case text-faint">
        CPU {(only?.cpu ?? 0).toFixed(2)} cores at {timeOfDay(only?.at ?? "")} (one five-minute step so far)
      </p>
    );
  }
  const t0 = new Date(points[0]?.at ?? 0).getTime();
  const t1 = new Date(points[points.length - 1]?.at ?? 0).getTime();
  const top = Math.max(...points.map((p) => p.cpu ?? 0), 0.01);
  const x = (p: (typeof points)[number]) => ((new Date(p.at).getTime() - t0) / Math.max(1, t1 - t0)) * W;
  const y = (p: (typeof points)[number]) => H - 4 - ((p.cpu ?? 0) / top) * (H - 8);
  const shown = at === null ? null : points[at];
  return (
    <div className="mt-3">
      <p className="mono-label text-faint">CPU in use, last 24 hours (cores, five-minute average)</p>
      <svg
        viewBox={`0 0 ${String(W)} ${String(H)}`}
        className="mt-1 h-14 w-full overflow-visible text-muted"
        role="img"
        aria-label={`CPU from ${Math.min(...points.map((p) => p.cpu ?? 0)).toFixed(2)} to ${top.toFixed(2)} cores`}
        onPointerMove={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          const px = ((event.clientX - box.left) / box.width) * W;
          let best = 0;
          points.forEach((p, i) => {
            if (Math.abs(x(p) - px) < Math.abs(x(points[best] ?? p) - px)) best = i;
          });
          setAt(best);
        }}
        onPointerLeave={() => {
          setAt(null);
        }}
      >
        <line x1={0} x2={W} y1={H - 4} y2={H - 4} stroke="currentColor" strokeOpacity={0.25} strokeWidth={1} />
        {/* A line per stretch without gaps: no values drawn where none were read. */}
        {segments(points).map((part) => (
          <polyline
            key={part[0]?.at}
            fill="none"
            stroke="var(--fg)"
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
            points={part.map((p) => `${x(p).toFixed(1)},${y(p).toFixed(1)}`).join(" ")}
          />
        ))}
        {shown ? (
          <>
            <line x1={x(shown)} x2={x(shown)} y1={0} y2={H - 4} stroke="currentColor" strokeOpacity={0.5} />
            <circle cx={x(shown)} cy={y(shown)} r={4} fill="var(--fg)" stroke="var(--bg-raised)" strokeWidth={2} />
          </>
        ) : null}
      </svg>
      <p className="mono-label mt-1 flex justify-between normal-case text-faint">
        <span>{shown ? `${timeOfDay(shown.at)}: ${(shown.cpu ?? 0).toFixed(2)} cores` : `peak ${top.toFixed(2)} cores`}</span>
        <button
          type="button"
          onClick={() => {
            setTable((v) => !v);
          }}
          className="hover:text-fg"
        >
          {table ? "Hide table" : "Show as table"}
        </button>
      </p>
      {table ? (
        <table className="mt-1 w-full text-xs" aria-label="CPU in use">
          <thead>
            <tr className="text-left text-faint">
              <th className="font-normal">From</th>
              <th className="text-right font-normal">Cores</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p) => (
              <tr key={p.at}>
                <td>{timeOfDay(p.at)}</td>
                <td className="text-right font-mono">{(p.cpu ?? 0).toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}

/** Availability over a day, a week and a month, the day's statuses and the CPU. */
export function HistorySection({ resourceId }: { resourceId: string }) {
  const { data } = useHistory(resourceId);
  // Also nothing for an answer of another shape (an older server).
  if (!data?.availability || !Array.isArray(data.day) || !Array.isArray(data.load)) return null;
  const tiles = [
    ["24 hours", data.availability.day],
    ["7 days", data.availability.week],
    ["30 days", data.availability.month],
  ] as const;
  return (
    <Section title="History">
      <dl className="mb-3 grid grid-cols-3 gap-2" aria-label="Availability">
        {tiles.map(([label, share]) => (
          <div key={label} className="rounded-md border border-line px-2 py-1.5">
            <dt className="mono-label text-faint">{label}</dt>
            <dd className="text-lg font-medium tracking-[-0.02em]">{percent(share)}</dd>
          </div>
        ))}
      </dl>
      <p className="sr-only">Availability: the share of known, not simulated time the resource was up.</p>
      <Strip history={data} />
      <CpuLine history={data} />
    </Section>
  );
}
