import { useEffect, useId, useRef, useState } from "react";

import type { AssistantInfo, Run, TargetKind } from "../api/client";
import { useAssistant, useDiagnosesFor, useStartDiagnosis } from "../api/queries";
import { useCan } from "../auth/session";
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

/** What the AI assistant receives and where it goes, before it is used (ADR 0012). */
function AssistantChoice({ info, use, onUse }: {
  info: AssistantInfo | undefined;
  use: boolean;
  onUse: (use: boolean) => void;
}) {
  const id = useId();
  if (!info) return null;
  if (!info.enabled) {
    return (
      <p className="mt-2 text-xs text-faint">
        Rule-based report: no data leaves this server.
        {info.switched_off ? null : " An administrator can add an AI assistant under Settings → AI."}
      </p>
    );
  }
  return (
    <div className="mt-3 rounded-lg border border-line p-3 text-xs">
      <label htmlFor={id} className="flex items-center gap-2 text-sm text-fg">
        <input
          id={id}
          type="checkbox"
          checked={use}
          onChange={(event) => {
            onUse(event.target.checked);
          }}
          className="accent-ember"
        />
        Let the AI assistant write the report
      </label>
      <p className="mt-2 text-muted">
        Sends to <span className="font-mono text-fg">{info.endpoint}</span> ({info.provider} ·{" "}
        {info.model}){info.zero_retention ? ", routed only to providers without data retention" : ""}:
      </p>
      <ul className="mt-1 list-disc space-y-0.5 pl-4 text-faint">
        {info.sends.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <p className="mt-2 text-faint">
        Its checks use the same read-only tools and its report the same citation check. Without
        it, the rule-based report is used.
      </p>
    </div>
  );
}

/**
 * Start a read-only investigation of a resource or incident and list recent ones.
 * `startRequested` (menu, palette, I key) starts it at once when no AI assistant is
 * configured; with one, it moves focus here first, where it says what would be sent.
 */
export function InvestigateSection({ kind, targetId, onOpen, startRequested = false, onStartHandled }: {
  kind: TargetKind;
  targetId: string;
  onOpen: (runId: string) => void;
  startRequested?: boolean;
  onStartHandled?: () => void;
}) {
  const start = useStartDiagnosis(onOpen);
  const can = useCan();
  const recent = useDiagnosesFor(targetId);
  const assistant = useAssistant();
  const [useAi, setUseAi] = useState(true);
  const withAi = useAi && assistant.data?.enabled === true;
  const button = useRef<HTMLButtonElement>(null);
  const enabled = assistant.data?.enabled;
  const { mutate } = start;
  useEffect(() => {
    if (!startRequested || enabled === undefined || !can.change) return;
    onStartHandled?.();
    if (enabled) {
      button.current?.focus(); // also scrolls it into view
    } else {
      mutate({ kind, id: targetId, useAssistant: false });
    }
  }, [startRequested, enabled, mutate, kind, targetId, onStartHandled, can.change]);
  const runs = recent.data ?? [];

  return (
    <Section title="Investigate">
      {can.change ? (
      <>
      <button
        ref={button}
        type="button"
        disabled={start.isPending}
        onClick={() => {
          start.mutate({ kind, id: targetId, useAssistant: withAi });
        }}
        className="rounded-md border border-ember/60 px-3 py-1.5 text-sm text-fg hover:border-ember hover:bg-ember/10 disabled:opacity-50"
      >
        {start.isPending ? "Starting…" : `Investigate this ${kind}`}
      </button>
      <p className="mt-2 text-xs text-faint">
        Runs read-only checks (status, dependencies, logs, recent changes) and cites every
        finding. Nothing is changed.
      </p>
      <AssistantChoice info={assistant.data} use={useAi} onUse={setUseAi} />
      {start.isError && (
        <p role="alert" className="mt-2 text-sm text-down">
          Could not start the investigation.
        </p>
      )}
      </>
      ) : (
        <p className="text-xs text-faint">
          Investigations are started by operators and administrators. Earlier ones are listed
          here.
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
