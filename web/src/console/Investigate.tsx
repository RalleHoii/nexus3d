import type { Run, TargetKind } from "../api/client";
import { useDiagnosesFor, useStartDiagnosis } from "../api/queries";
import { localTime, timeAgo } from "../ui/time";
import { Section } from "./Section";

const RUN_LABEL: Record<Run["state"], string> = {
  queued: "queued",
  running: "running",
  succeeded: "done",
  failed: "failed",
  cancelled: "cancelled",
};

function outcome(run: Run): string {
  if (run.state !== "succeeded" || !run.verdict) return RUN_LABEL[run.state];
  return run.verdict;
}

/** Start a read-only investigation of a resource or incident and list recent ones. */
export function InvestigateSection({ kind, targetId, onOpen }: {
  kind: TargetKind;
  targetId: string;
  onOpen: (runId: string) => void;
}) {
  const start = useStartDiagnosis(onOpen);
  const recent = useDiagnosesFor(targetId);
  const runs = recent.data ?? [];

  return (
    <Section title="Investigate">
      <button
        type="button"
        disabled={start.isPending}
        onClick={() => {
          start.mutate({ kind, id: targetId });
        }}
        className="rounded-md border border-ember/60 px-3 py-1.5 text-sm text-fg hover:border-ember hover:bg-ember/10 disabled:opacity-50"
      >
        {start.isPending ? "Starting…" : `Investigate this ${kind}`}
      </button>
      <p className="mt-2 text-xs text-faint">
        Runs read-only checks (status, dependencies, logs, recent changes) and cites every
        finding. Nothing is changed.
      </p>
      {start.isError && (
        <p role="alert" className="mt-2 text-sm text-down">
          Could not start the investigation.
        </p>
      )}
      {runs.length > 0 && (
        <ul aria-label="Recent investigations" className="mt-3 space-y-1">
          {runs.map((run) => (
            <li key={run.id}>
              <button
                type="button"
                onClick={() => {
                  onOpen(run.id);
                }}
                className="flex w-full items-center gap-2 text-left text-sm hover:text-ember"
              >
                <span className="mono-label w-24 shrink-0 text-muted">{outcome(run)}</span>
                <time dateTime={run.created_at} title={localTime(run.created_at)} className="text-faint">
                  {timeAgo(run.created_at)}
                </time>
                <span className="truncate text-faint">by {run.requested_by}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
