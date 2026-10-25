import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Source } from "../api/client";
import { useSettings } from "../settings/useSettings";
import { recall, remember } from "../ui/remember";

interface Step {
  label: string;
  done: boolean;
  action: string;
  run: () => void;
}

/**
 * The first things worth doing on a new installation (product review), for
 * administrators, until each is done or the list is put away.
 */
export function GettingStarted({ sources, onAdd, onSettings }: {
  sources: readonly Source[];
  onAdd: () => void;
  onSettings: (tab: string) => void;
}) {
  const [hidden, setHidden] = useState(() => recall("getting-started") === "hidden");
  const settings = useSettings().data;
  const channels = useQuery({
    queryKey: ["alert-channels"],
    queryFn: ({ signal }) => api.alertChannels(signal),
    enabled: !hidden,
  }).data;
  const backups = useQuery({
    queryKey: ["backups"],
    queryFn: ({ signal }) => api.backups(signal),
    enabled: !hidden,
  }).data;
  if (hidden || !settings || !channels || !backups) return null;
  const steps: Step[] = [
    { label: "Add what you run", done: sources.some((s) => s.kind !== "mock"), action: "Add something", run: onAdd },
    { label: "Get a message when it fails", done: channels.length > 0, action: "Set up alerts", run: () => { onSettings("Alerts"); } },
    {
      label: "Keep copies of the database",
      done: !backups.available || backups.interval_hours > 0,
      action: "Set up copies",
      run: () => { onSettings("Backup"); },
    },
    { label: "Switch the demo off", done: !settings.demo.enabled, action: "Turn off demo", run: () => { onSettings("Demo"); } },
  ];
  const left = steps.filter((s) => !s.done).length;
  if (left === 0) return null;
  return (
    <section aria-label="Getting started" className="border-b border-line px-4 py-3">
      <h2 className="mono-label flex items-center justify-between text-faint">
        Getting started · {steps.length - left} of {steps.length}
        <button
          type="button"
          onClick={() => {
            setHidden(true);
            remember("getting-started", "hidden");
          }}
          className="normal-case text-faint hover:text-fg"
        >
          Hide
        </button>
      </h2>
      <ol className="mt-2 space-y-1">
        {steps.map((step) => (
          <li key={step.label} className="flex items-center gap-2 text-sm">
            <span aria-hidden className={step.done ? "text-healthy" : "text-faint"}>
              {step.done ? "✓" : "○"}
            </span>
            <span className={`flex-1 ${step.done ? "text-faint line-through" : "text-fg"}`}>
              {step.label}
              <span className="sr-only">{step.done ? " (done)" : ""}</span>
            </span>
            {step.done ? null : (
              <button
                type="button"
                onClick={step.run}
                className="mono-label rounded-md border border-line px-2 py-0.5 text-muted hover:border-line-strong hover:text-fg"
              >
                {step.action}
              </button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
