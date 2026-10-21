import { useQueryClient } from "@tanstack/react-query";
import { type ComponentType, useState } from "react";

import { api, type ConsoleSettings } from "../api/client";
import { BackupPanel } from "./BackupPanel";
import { InventoryPanel } from "./InventoryPanel";
import { Choice, Panel } from "./kit";
import {
  AssistantPanel,
  DemoPanel,
  DockerPanel,
  type PanelProps,
  ProxyPanel,
  WebsitesPanel,
} from "./panels";

/** First step: set up from scratch, or restore an exported configuration. */
function StartPanel(props: PanelProps) {
  const [restore, setRestore] = useState(false);
  if (restore) {
    return (
      <>
        <BackupPanel {...props} importOnly submitLabel="Import and finish" />
        <button type="button" onClick={() => { setRestore(false); }} className="mono-label mt-4 text-muted hover:text-fg">
          ← Set up step by step instead
        </button>
      </>
    );
  }
  return (
    <Panel title="Welcome" intro="Set Nexus3d up step by step, or bring the configuration of another installation.">
      <div className="space-y-2">
        <Choice name="start" checked={!restore} onChange={() => { setRestore(false); }} label="Set up step by step" hint="Demo, websites, Docker hosts, devices, AI and proxy; every step can be skipped." />
        <Choice name="start" checked={restore} onChange={() => { setRestore(true); }} label="Import a configuration file" hint="A file exported from Nexus3d (Settings → Backup) or a nexus.yaml." />
      </div>
      <button type="button" onClick={() => props.onSaved?.()} className="mt-5 rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg">
        Continue
      </button>
    </Panel>
  );
}

interface Step {
  label: string;
  Panel: ComponentType<PanelProps>;
  /** Checks run after saving: stay on the step to see their results. */
  stays?: boolean;
}

const FIRST: Step = { label: "Start", Panel: StartPanel };
const STEPS: Step[] = [
  FIRST,
  { label: "Demo", Panel: DemoPanel },
  { label: "Websites", Panel: WebsitesPanel, stays: true },
  { label: "Docker", Panel: DockerPanel, stays: true },
  { label: "By hand", Panel: InventoryPanel },
  { label: "AI", Panel: AssistantPanel },
  { label: "Proxy", Panel: ProxyPanel },
];

/** First-run assistant: one step per setting, each saved on its own. */
export function Wizard({ settings }: { settings: ConsoleSettings }) {
  const client = useQueryClient();
  const [index, setIndex] = useState(0);
  const [finishing, setFinishing] = useState(false);
  const step = STEPS[index] ?? FIRST;
  const last = index === STEPS.length - 1;

  const finish = () => {
    setFinishing(true);
    void api
      .setOnboarding(true)
      .then((updated) => {
        client.setQueryData(["settings"], updated);
      })
      .finally(() => {
        setFinishing(false);
      });
  };
  const next = () => {
    if (last) finish();
    else setIndex(index + 1);
  };

  return (
    <main className="grid min-h-svh place-items-center p-6">
      <div className="w-full max-w-xl rounded-2xl border border-line bg-raised p-8">
        <div className="flex items-baseline justify-between gap-4">
          <p className="inline-flex items-baseline gap-0.5 text-lg font-medium tracking-[-0.01em]">
            Nexus3d
            <span aria-hidden className="inline-block h-[0.18em] w-[0.55em] rounded-[1px] bg-ember" />
          </p>
          <p className="mono-label text-faint">
            Setup · step {index + 1} of {STEPS.length}
          </p>
        </div>
        <ol aria-label="Setup steps" className="mt-4 flex gap-1">
          {STEPS.map((s, i) => (
            <li
              key={s.label}
              aria-current={i === index ? "step" : undefined}
              className={`h-1 flex-1 rounded-full ${i <= index ? "bg-ember" : "bg-line"}`}
            >
              <span className="sr-only">{s.label}</span>
            </li>
          ))}
        </ol>
        <div className="mt-8">
          <step.Panel
            key={step.label}
            settings={settings}
            submitLabel={step.stays ? "Save and check" : last ? "Save and finish" : "Save and continue"}
            onSaved={step.stays ? undefined : next}
          />
        </div>
        <div className="mt-8 flex items-center justify-between border-t border-line pt-4">
          <button
            type="button"
            disabled={index === 0}
            onClick={() => {
              setIndex(index - 1);
            }}
            className="mono-label text-muted hover:text-fg disabled:opacity-40"
          >
            Back
          </button>
          <div className="flex items-center gap-4">
            <button
              type="button"
              disabled={finishing}
              onClick={finish}
              className="mono-label text-faint hover:text-fg"
            >
              Skip setup
            </button>
            <button
              type="button"
              disabled={finishing}
              onClick={next}
              className="mono-label rounded-md border border-line px-3 py-1.5 text-muted hover:border-line-strong hover:text-fg"
            >
              {last ? "Open the console" : "Next"}
            </button>
          </div>
        </div>
        <p className="mt-4 text-sm text-faint">Everything here can be changed later under Settings.</p>
      </div>
    </main>
  );
}
