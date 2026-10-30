import { useEffect, useRef, useState } from "react";

import type { Rehearsal } from "../api/client";
import {
  useRehearsal,
  useRehearsalControl,
  useScenarios,
  useSimulation,
  useSimulationControl,
} from "../api/queries";
import { useCan } from "../auth/session";
import { useToasts } from "../manage/toast";
import { errorText } from "../settings/save";
import { timeOfDay } from "../ui/time";
import { ScenarioEditor } from "./Scenarios";

/**
 * Header control for simulations: faults of the demo source, and rehearsals of
 * failures on the own inventory (ADR 0028). Neither touches real infrastructure.
 */
export function SimulationMenu() {
  const { data: simulation } = useSimulation();
  const { data: rehearsal } = useRehearsal();
  const { activate, deactivate, clear } = useSimulationControl();
  const can = useCan();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => {
      window.removeEventListener("mousedown", close);
    };
  }, [open]);

  if (!simulation && !rehearsal) return null;
  const busy = activate.isPending || deactivate.isPending || clear.isPending || !can.change;
  const active = simulation?.faults.filter((f) => f.active) ?? [];
  const running = (rehearsal?.running ? 1 : 0) + active.length;

  return (
    <div
      ref={root}
      className="relative"
      onKeyDown={(event) => {
        // Escape closes only the menu (not an open detail panel) and keeps focus here.
        if (event.key !== "Escape" || !open) return;
        event.stopPropagation();
        setOpen(false);
        trigger.current?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-expanded={open}
        aria-controls="simulation-menu"
        onClick={() => {
          setOpen((v) => !v);
        }}
        title="Simulate"
        className="mono-label flex h-8 items-center gap-1 whitespace-nowrap rounded-md border border-line px-1.5 text-muted sm:px-2 hover:border-line-strong hover:text-fg aria-expanded:border-line-strong aria-expanded:text-fg sm:px-2.5"
      >
        <svg aria-hidden viewBox="0 0 16 16" className="h-3.5 w-3.5 sm:hidden" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M6 2h4M6.75 2v4.5L3 13a1 1 0 0 0 .87 1.5h8.26A1 1 0 0 0 13 13L9.25 6.5V2" />
        </svg>
        <span className="sr-only sm:not-sr-only">Simulate</span>
        {running > 0 && ` (${String(running)})`}
      </button>
      {open && (
        <div
          id="simulation-menu"
          className="fixed inset-x-0 bottom-0 z-30 max-h-[70svh] overflow-y-auto md:absolute md:inset-x-auto md:bottom-auto md:right-0 md:top-full lg:left-0 lg:right-auto md:mt-2 md:max-h-[80svh] md:w-80 rounded-lg border border-line-strong bg-raised p-2 shadow-[0_20px_60px_-20px_rgb(0_0_0/0.9)]"
        >
          {simulation ? (
            <section aria-label="Demo faults">
              <p className="px-2 pb-2 pt-1 text-xs text-faint">
                Fault simulation changes only what the demo source reports. No real infrastructure is
                touched.
                {can.change ? "" : " Operators and administrators start and stop faults."}
              </p>
              <ul aria-label="Faults" className="space-y-0.5">
                {simulation.faults.map((f) => (
                  <li key={f.name}>
                    <button
                      type="button"
                      aria-pressed={f.active}
                      disabled={busy}
                      onClick={() => {
                        if (f.active) deactivate.mutate(f.name);
                        else activate.mutate(f.name);
                      }}
                      className="w-full rounded-md px-2 py-1.5 text-left hover:bg-elev disabled:opacity-60 aria-pressed:bg-elev"
                    >
                      <span className="flex items-center justify-between gap-2 text-sm">
                        {f.title}
                        <span className={`mono-label ${f.active ? "text-degraded" : "text-faint"}`}>
                          {f.active ? "active" : "off"}
                        </span>
                      </span>
                      <span className="block text-xs text-muted">{f.description}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                disabled={busy || active.length === 0}
                onClick={() => {
                  clear.mutate();
                }}
                className="mono-label mt-2 w-full rounded-md border border-line px-2 py-1.5 text-muted hover:text-fg disabled:opacity-40"
              >
                Stop all
              </button>
            </section>
          ) : null}
          {rehearsal ? (
            <Rehearsals
              rehearsal={rehearsal}
              open={open}
              divided={simulation !== undefined}
              onEdit={() => {
                setOpen(false);
                setEditing(true);
              }}
            />
          ) : null}
        </div>
      )}
      {editing ? (
        <ScenarioEditor
          onClose={() => {
            setEditing(false);
          }}
        />
      ) : null}
    </div>
  );
}

/** Rehearsals in the menu: the one running, the scenarios, and their editor. */
function Rehearsals({
  rehearsal,
  open,
  divided,
  onEdit,
}: {
  rehearsal: Rehearsal;
  open: boolean;
  divided: boolean;
  onEdit: () => void;
}) {
  const can = useCan();
  const scenarios = useScenarios(open);
  const { scenario, stop } = useRehearsalControl();
  const toasts = useToasts();
  const busy = scenario.isPending || stop.isPending || !can.change;
  const onError = (error: unknown) => {
    toasts.show({ message: errorText(error), tone: "error" });
  };

  return (
    <section aria-label="Rehearsals" className={divided ? "mt-2 border-t border-line pt-2" : ""}>
      <p className="px-2 pb-2 pt-1 text-xs text-faint">
        A rehearsal lets your own resources fail, simulated, to see what follows: incidents,
        impact and alerts, all marked simulated. No real infrastructure is touched.
        {can.change ? "" : " Operators and administrators start and stop rehearsals."}
      </p>
      {rehearsal.running ? (
        <div className="mb-2 rounded-md bg-elev px-2 py-1.5 text-sm">
          <span className="flex items-center justify-between gap-2">
            {rehearsal.title}
            <span className="mono-label text-down">running</span>
          </span>
          <span className="block text-xs text-muted">
            {rehearsal.ends_at ? `Ends at ${timeOfDay(rehearsal.ends_at)}` : ""}
            {rehearsal.steps > 1 ? `, step ${String(rehearsal.done)} of ${String(rehearsal.steps)}` : ""}
          </span>
          <button
            type="button"
            disabled={busy || !rehearsal.name}
            onClick={() => {
              stop.mutate(undefined, { onError });
            }}
            className="mono-label mt-1.5 w-full rounded-md border border-line px-2 py-1 text-muted hover:text-fg disabled:opacity-40"
          >
            Stop rehearsal
          </button>
        </div>
      ) : null}
      {scenarios.data && scenarios.data.length > 0 ? (
        <ul aria-label="Scenarios" className="space-y-0.5">
          {scenarios.data.map((s) => (
            <li key={s.name}>
              <button
                type="button"
                disabled={busy || rehearsal.running}
                onClick={() => {
                  scenario.mutate(s.name, { onError });
                }}
                className="w-full rounded-md px-2 py-1.5 text-left hover:bg-elev disabled:opacity-60"
              >
                <span className="flex items-center justify-between gap-2 text-sm">
                  {s.title}
                  <span className="mono-label text-faint">
                    {String(Math.round(s.duration / 60))} min
                  </span>
                </span>
                <span className="block text-xs text-muted">
                  {s.description ?? `${String(s.steps.length)} ${s.steps.length === 1 ? "step" : "steps"}`}
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-2 pb-1 text-xs text-muted">
          {scenarios.isError
            ? "Could not load the scenarios."
            : scenarios.data
              ? "No scenarios yet. Right-click a resource and pick “What if this fails?” to rehearse one failure."
              : "Loading scenarios…"}
        </p>
      )}
      {can.change ? (
        <button
          type="button"
          onClick={onEdit}
          className="mono-label mt-2 w-full rounded-md border border-line px-2 py-1.5 text-muted hover:text-fg"
        >
          Edit scenarios…
        </button>
      ) : null}
    </section>
  );
}

/** Always visible while a simulation or rehearsal runs, so simulated data is never
 * mistaken for real. */
export function SimulationBanner() {
  const { data: simulation } = useSimulation();
  const { data: rehearsal } = useRehearsal();
  const { stop } = useRehearsalControl();
  const can = useCan();
  const toasts = useToasts();
  const active = simulation?.faults.filter((f) => f.active) ?? [];
  return (
    <>
      {active.length > 0 ? (
        <p
          role="status"
          className="border-b border-degraded/30 bg-degraded/10 px-4 py-2 text-sm text-degraded"
        >
          Simulation active: {active.map((f) => f.title).join(", ")}. Statuses and incidents marked
          “sim” are simulated; no real infrastructure is affected.
        </p>
      ) : null}
      {rehearsal?.running ? (
        <div
          role="status"
          aria-label="Rehearsal"
          className="flex items-center gap-3 border-b border-degraded/30 bg-degraded/10 px-4 py-2 text-sm text-degraded"
        >
          <span>
            Rehearsal running: {rehearsal.title}
            {rehearsal.actor ? `, started by ${rehearsal.actor}` : ""}
            {rehearsal.ends_at ? `, until ${timeOfDay(rehearsal.ends_at)}` : ""}. Statuses and
            incidents marked “sim” are simulated; no real infrastructure is affected.
          </span>
          {/* Without its name it touches resources outside the user's area. */}
          {can.change && rehearsal.name ? (
            <button
              type="button"
              disabled={stop.isPending}
              onClick={() => {
                stop.mutate(undefined, {
                  onError: (error) => {
                    toasts.show({ message: errorText(error), tone: "error" });
                  },
                });
              }}
              className="mono-label ml-auto shrink-0 rounded-md border border-degraded/40 px-2.5 py-1 hover:bg-degraded/10 disabled:opacity-60"
            >
              Stop
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
