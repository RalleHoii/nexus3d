import { useEffect, useRef, useState } from "react";

import { useSimulation, useSimulationControl } from "../api/queries";
import { useCan } from "../auth/session";

/** Header control to start and stop simulated faults (demo source only). */
export function SimulationMenu() {
  const { data: simulation } = useSimulation();
  const { activate, deactivate, clear } = useSimulationControl();
  const can = useCan();
  const [open, setOpen] = useState(false);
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

  if (!simulation) return null;
  const busy = activate.isPending || deactivate.isPending || clear.isPending || !can.change;
  const active = simulation.faults.filter((f) => f.active);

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
        className="mono-label rounded-md border border-line px-2.5 py-1 text-muted hover:border-line-strong hover:text-fg aria-expanded:border-line-strong aria-expanded:text-fg"
      >
        Simulate{active.length > 0 && ` (${String(active.length)})`}
      </button>
      {open && (
        <div
          id="simulation-menu"
          className="absolute left-0 top-full z-20 mt-2 w-80 rounded-lg border border-line-strong bg-raised p-2 shadow-[0_20px_60px_-20px_rgb(0_0_0/0.9)]"
        >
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
        </div>
      )}
    </div>
  );
}

/** Always visible while a simulation runs, so simulated data is never mistaken for real. */
export function SimulationBanner() {
  const { data: simulation } = useSimulation();
  const active = simulation?.faults.filter((f) => f.active) ?? [];
  if (active.length === 0) return null;
  return (
    <p
      role="status"
      className="border-b border-degraded/30 bg-degraded/10 px-4 py-2 text-sm text-degraded"
    >
      Simulation active: {active.map((f) => f.title).join(", ")}. Statuses and incidents marked
      “sim” are simulated; no real infrastructure is affected.
    </p>
  );
}
