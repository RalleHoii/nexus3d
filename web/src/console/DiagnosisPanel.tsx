import { useCallback, useState } from "react";

import type { Evidence, Report, Resource, RunDetail } from "../api/client";
import { useCancelDiagnosis, useDiagnosis } from "../api/queries";
import { failureText } from "../chat/failures";
import { localTime, timeAgo } from "../ui/time";
import { useEscape } from "../ui/useEscape";
import { Section } from "./Section";
import { EvidenceDialog } from "./EvidenceDialog";
import { SimBadge } from "./SimBadge";

const VERDICT: Record<Report["verdict"], { label: string; className: string }> = {
  identified: { label: "Cause identified", className: "border-healthy/50 text-healthy" },
  probable: { label: "Probable cause", className: "border-degraded/50 text-degraded" },
  inconclusive: { label: "Inconclusive", className: "border-line-strong text-muted" },
};

function EvidenceChips({ ids, byId, onOpen }: {
  ids: readonly string[];
  byId: ReadonlyMap<string, Evidence>;
  onOpen: (evidence: Evidence) => void;
}) {
  if (ids.length === 0) return null;
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">
      {ids.map((id) => {
        const evidence = byId.get(id);
        return evidence ? (
          <button
            key={id}
            type="button"
            onClick={() => {
              onOpen(evidence);
            }}
            title={`${evidence.tool} on ${evidence.resource_name ?? "resource"}`}
            className="mono-label rounded border border-line px-1 py-px text-[0.6rem] normal-case text-steel hover:border-steel"
          >
            {evidence.tool} · {evidence.resource_name}
          </button>
        ) : null;
      })}
    </span>
  );
}

function List({ items }: { items: readonly string[] }) {
  return (
    <ul className="list-disc space-y-1 pl-4 text-sm text-muted marker:text-faint">
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </ul>
  );
}

function tokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

/** Who wrote the report, and what the AI stage cost. */
function Authorship({ report, run }: { report: Report; run: RunDetail | undefined }) {
  const ai = run?.assistant;
  return (
    <div className="mono-label mt-3 space-y-1 normal-case text-faint">
      <p>
        {report.author === "rules"
          ? "Rule-based report"
          : `Written by ${report.author.slice(report.author.indexOf(":") + 1)}, citations checked by Nexus3d`}
      </p>
      {ai && ai.turns > 0 && (
        <p>
          AI: {ai.provider} · {ai.turns} turn(s) · {tokens(ai.input_tokens)} in /{" "}
          {tokens(ai.output_tokens)} out tokens
          {ai.served_by && ai.served_by !== ai.model && ` · answered by ${ai.served_by}`}
        </p>
      )}
      {ai?.failure && (
        <p role="status" className="text-degraded">
          The AI assistant did not finish: {failureText(ai.failure)}. This is the rule-based report.
        </p>
      )}
    </div>
  );
}

export function DiagnosisPanel({ runId, byId, onSelectResource, onClose }: {
  runId: string;
  byId: ReadonlyMap<string, Resource>;
  onSelectResource: (id: string) => void;
  onClose: () => void;
}) {
  const { data: run, isError } = useDiagnosis(runId);
  const cancel = useCancelDiagnosis();
  const [open, setOpen] = useState<Evidence | null>(null);
  const closeEvidence = useCallback(() => {
    setOpen(null);
  }, []);
  // While evidence is shown, Escape closes only the evidence, wherever the focus is.
  useEscape(open ? closeEvidence : onClose);

  const evidence = new Map((run?.evidence ?? []).map((e) => [e.id, e]));
  const active = run?.state === "queued" || run?.state === "running";
  const report = run?.report ?? null;

  return (
    <aside
      aria-label="Investigation"
      aria-busy={active}
      className="fixed inset-0 z-30 flex flex-col overflow-y-auto bg-raised md:inset-auto md:bottom-0 md:right-0 md:top-12 md:w-[420px] md:border-l md:border-line md:shadow-[-20px_0_60px_-20px_rgb(0_0_0/0.6)] lg:static lg:z-auto lg:shrink-0 lg:shadow-none"
    >
      <div className="flex items-start justify-between gap-3 p-4">
        <div className="min-w-0">
          <p className="mono-label text-faint">Investigation · read-only</p>
          <h2 className="mt-1 text-xl font-medium tracking-[-0.02em]">{run?.target_name ?? "…"}</h2>
          {run && (
            <p className="mono-label mt-2 normal-case text-faint">
              <time dateTime={run.created_at} title={localTime(run.created_at)}>
                started {timeAgo(run.created_at)}
              </time>{" "}
              by {run.requested_by} · {run.tool_calls} checks
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close investigation"
          className="rounded p-1 text-muted hover:bg-elev hover:text-fg"
        >
          ✕
        </button>
      </div>

      {isError && <p className="px-4 text-sm text-down">Could not load the investigation.</p>}

      {active && (
        <div className="mx-4 flex items-center justify-between gap-3 rounded-lg border border-line p-3">
          <p role="status" className="text-sm text-muted">
            <span aria-hidden className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-ember" />
            {run.state === "queued" ? "Waiting to start…" : "Running read-only checks…"}
          </p>
          <button
            type="button"
            disabled={cancel.isPending}
            onClick={() => {
              cancel.mutate(run.id);
            }}
            className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:text-fg"
          >
            Cancel
          </button>
        </div>
      )}

      {run && !active && !report && (
        <p className="px-4 text-sm text-muted">
          {run.state === "cancelled"
            ? "The investigation was cancelled."
            : `The investigation failed (${run.failure ?? "unknown reason"}).`}
        </p>
      )}

      {report && (
        <>
          <div className="px-4 pb-4">
            <p className="flex flex-wrap items-center gap-2">
              <span className={`mono-label rounded border px-2 py-1 ${VERDICT[report.verdict].className}`}>
                {VERDICT[report.verdict].label}
              </span>
              <span className="mono-label text-faint">confidence {report.confidence}</span>
              {run?.simulated && <SimBadge />}
            </p>
            <p className="mt-3 leading-relaxed">{report.summary}</p>
            <Authorship report={report} run={run} />
          </div>

          {report.causes.length > 0 && (
            <Section title="Causes">
              <ol className="space-y-3">
                {report.causes.map((cause) => (
                  <li key={cause.resource_id} className="text-sm">
                    <p className="flex items-center gap-2">
                      <span className="font-mono text-faint">#{cause.rank}</span>
                      <button
                        type="button"
                        disabled={!byId.has(cause.resource_id)}
                        onClick={() => {
                          onSelectResource(cause.resource_id);
                        }}
                        className="font-medium hover:text-ember disabled:text-fg"
                      >
                        {cause.resource_name}
                      </button>
                    </p>
                    <p className="mt-1 text-muted">
                      {cause.explanation}
                      <EvidenceChips ids={cause.evidence_ids} byId={evidence} onOpen={setOpen} />
                    </p>
                  </li>
                ))}
              </ol>
            </Section>
          )}

          <Section title="Findings">
            <ul className="space-y-2">
              {report.findings.map((finding, i) => (
                <li key={i} className="text-sm">
                  <span
                    className={`mono-label mr-2 rounded px-1 py-px text-[0.6rem] ${finding.kind === "fact" ? "bg-elev text-fg" : "border border-dashed border-line-strong text-muted"}`}
                  >
                    {finding.kind}
                  </span>
                  {finding.statement}
                  <EvidenceChips ids={finding.evidence_ids} byId={evidence} onOpen={setOpen} />
                </li>
              ))}
            </ul>
          </Section>

          {report.uncertainties.length > 0 && (
            <Section title="Uncertainties">
              <List items={report.uncertainties} />
            </Section>
          )}
          {report.missing_data.length > 0 && (
            <Section title="Missing data">
              <List items={report.missing_data} />
            </Section>
          )}
          {report.next_steps.length > 0 && (
            <Section
              title={
                report.author === "rules"
                  ? "Suggested next steps"
                  : "Suggested next steps (written by the model, not verified)"
              }
            >
              <List items={report.next_steps} />
            </Section>
          )}
          <Section title={`Checks (${String(report.checks.length)})`}>
            <ul className="space-y-1 font-mono text-xs">
              {report.checks.map((check, i) => (
                <li key={i} className="flex items-center gap-2">
                  <span
                    className={
                      check.outcome === "success"
                        ? "text-healthy"
                        : check.outcome === "denied"
                          ? "text-degraded"
                          : "text-down"
                    }
                  >
                    {check.outcome}
                  </span>
                  <span>{check.tool}</span>
                  <span className="truncate text-faint">{check.resource_name}</span>
                  {check.error && <span className="text-faint">({check.error})</span>}
                </li>
              ))}
            </ul>
          </Section>
          {report.validation_notes.length > 0 && (
            <Section title="Citation check">
              <List items={report.validation_notes} />
            </Section>
          )}
        </>
      )}
      {open && (
        <EvidenceDialog evidence={open} onClose={closeEvidence} />
      )}
    </aside>
  );
}
