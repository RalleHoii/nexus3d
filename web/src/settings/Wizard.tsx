import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type ConsoleSettings } from "../api/client";
import { MOD } from "../ui/keys";
import { BackupPanel } from "./BackupPanel";
import { Choice, Panel, Pinned, Submit } from "./kit";
import { AssistantPanel } from "./panels";
import { errorText, useSave } from "./save";
import { WatchStep } from "./WatchStep";

const STEPS = ["Welcome", "What to watch", "AI", "Done"] as const;

/** Step 1: start fresh (with or without the demo) or restore a configuration. */
function WelcomeStep({ settings, onNext, onImported }: {
  settings: ConsoleSettings;
  onNext: () => void;
  onImported: () => void;
}) {
  const [restore, setRestore] = useState(false);
  const [demo, setDemo] = useState(settings.demo.enabled);
  const save = useSave(api.setDemo);
  if (restore) {
    return (
      <>
        <BackupPanel settings={settings} importOnly submitLabel="Import and finish" onSaved={onImported} />
        <button type="button" onClick={() => { setRestore(false); }} className="mono-label mt-4 text-muted hover:text-fg">
          ← Start fresh instead
        </button>
      </>
    );
  }
  return (
    <Panel title="Welcome" intro="Nexus3d shows your infrastructure as a live map and investigates outages. It only reads: it never changes anything it watches.">
      <div className="space-y-2">
        <Choice name="start" checked={!restore} onChange={() => { setRestore(false); }} label="Start fresh" hint="Add websites, devices and Docker hosts in the next step." />
        <Choice name="start" checked={restore} onChange={() => { setRestore(true); }} label="Import a configuration file" hint="A file exported from Nexus3d (Settings → Backup) or a nexus.yaml." />
      </div>
      <div className="mt-5">
        {settings.demo.pinned ? (
          <Pinned what="NEXUS3D_DEMO" />
        ) : (
          <label className="flex items-start gap-3 text-sm">
            <input
              type="checkbox"
              checked={demo}
              disabled={save.isPending}
              onChange={(e) => {
                // Saved at once, like everything in the assistant (Next skips nothing).
                const enabled = e.target.checked;
                setDemo(enabled);
                save.mutate(enabled, { onError: () => { setDemo(!enabled); } });
              }}
              className="mt-0.5 accent-[var(--ember)]"
            />
            <span>
              Show the demo next to my own infrastructure
              <span className="block text-muted">A fictional self-hoster to try failures and investigations. Can be switched off any time.</span>
            </span>
          </label>
        )}
      </div>
      {save.error ? <p role="alert" className="mt-3 text-sm text-down">{errorText(save.error)}</p> : null}
      <button type="button" onClick={onNext} className="mt-6 rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg">
        Continue
      </button>
    </Panel>
  );
}

/** Step 4: a summary, the proxy confirmed if one was seen, and the ways around. */
function DoneStep({ settings, onFinish, finishing }: {
  settings: ConsoleSettings;
  onFinish: () => void;
  finishing: boolean;
}) {
  const proxy = settings.proxy;
  const save = useSave(api.setProxy);
  const count = (kind: string) =>
    settings.sources
      .filter((s) => s.kind === kind)
      .reduce((n, s) => n + (s.kind === "probe" ? s.endpoints.length : s.kind === "manual" ? (s.resources?.length ?? 0) : 1), 0);
  const watched = [
    [count("probe"), "website", "websites"],
    [count("manual"), "device or service", "devices and services"],
    [count("docker"), "Docker host", "Docker hosts"],
  ] as const;
  const summary = watched.filter(([n]) => n > 0).map(([n, one, many]) => `${String(n)} ${n === 1 ? one : many}`);
  return (
    <Panel
      title="Ready"
      intro={
        summary.length
          ? `Nexus3d watches ${summary.join(", ")}${settings.demo.enabled ? ", next to the demo" : ""}.`
          : settings.demo.enabled
            ? "The demo is on. Add your own infrastructure whenever you like."
            : "Nothing to watch yet: add it in the console."
      }
    >
      {!proxy.pinned && proxy.detected ? (
        <div className="rounded-md border border-line p-4 text-sm">
          {proxy.behind_proxy ? (
            <p className="text-healthy">The reverse proxy in front of Nexus3d is trusted for visitors’ addresses.</p>
          ) : (
            <>
              <p className="text-fg">This page reached Nexus3d through a reverse proxy.</p>
              <p className="mt-1 text-muted">
                Trust the address it forwards, so that password guessing is slowed down per visitor and the audit log shows who it was?
              </p>
              <button
                type="button"
                disabled={save.isPending}
                onClick={() => { save.mutate(true); }}
                className="mt-3 rounded-md border border-line-strong px-3 py-1.5 text-fg hover:border-ember disabled:opacity-60"
              >
                Trust the proxy
              </button>
              {save.error ? <p role="alert" className="mt-2 text-down">{errorText(save.error)}</p> : null}
            </>
          )}
        </div>
      ) : null}
      <ul aria-label="Ways around" className="mt-5 grid grid-cols-2 gap-2 text-sm">
        {[
          ["+ Add or N", "websites, devices, Docker hosts"],
          ["Right click", "the actions of a resource or zone"],
          [`${MOD}K`, "search everything, run any action"],
          ["?", "all keyboard shortcuts"],
        ].map(([keys, what]) => (
          <li key={keys} className="rounded-md border border-line p-3">
            <kbd className="font-mono text-xs text-fg">{keys}</kbd>
            <span className="mt-1 block text-muted">{what}</span>
          </li>
        ))}
      </ul>
      <button type="button" disabled={finishing} onClick={onFinish} className="mt-6 rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60">
        Open the console
      </button>
    </Panel>
  );
}

/** No AI, or which provider (ADR 0026). "No AI" switches every AI element off. */
function AiStep({ settings, onNext }: { settings: ConsoleSettings; onNext: () => void }) {
  const [use, setUse] = useState(settings.ai.enabled && settings.assistant.provider !== "none");
  const save = useSave(api.setAi);
  if (settings.ai.pinned && !settings.ai.enabled) {
    return (
      <div className="space-y-4">
        <h2 className="text-xl font-medium tracking-[-0.02em]">AI</h2>
        <p className="text-sm text-muted">
          AI is switched off by the server&apos;s configuration (NEXUS3D_AI_ENABLED): nothing of it is shown and
          nothing is sent anywhere.
        </p>
        <button type="button" onClick={onNext} className="rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg">
          Continue
        </button>
      </div>
    );
  }
  if (settings.ai.pinned) return <AssistantPanel settings={settings} submitLabel="Save and continue" onSaved={onNext} />;
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-medium tracking-[-0.02em]">AI (optional)</h2>
        <p className="mt-2 text-sm text-muted">
          Nexus3d works fully without AI. With an assistant you can ask questions on the right, let it write
          investigation reports and describe your setup in your own words; it only ever reads.
        </p>
      </div>
      <div className="space-y-2">
        <Choice
          name="wizard-ai"
          checked={!use}
          onChange={() => {
            setUse(false);
          }}
          label="No AI"
          hint="Nothing of it is shown, nothing is sent anywhere. Can be switched on later under Settings → AI."
        />
        <Choice
          name="wizard-ai"
          checked={use}
          onChange={() => {
            setUse(true);
          }}
          label="Use an AI assistant"
          hint="Anthropic, OpenAI, OpenRouter, Gemini, Mistral, or a local model."
        />
      </div>
      {use ? (
        <AssistantPanel
          settings={settings}
          submitLabel="Save and continue"
          onSaved={() => {
            if (settings.ai.enabled) onNext();
            else save.mutate(true, { onSuccess: onNext });
          }}
        />
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(false, { onSuccess: onNext });
          }}
        >
          <Submit label="Continue without AI" busy={save.isPending} error={save.error} saved={false} />
        </form>
      )}
    </div>
  );
}

/** First-run assistant in four steps; everything is saved as it is entered. */
export function Wizard({ settings }: { settings: ConsoleSettings }) {
  const client = useQueryClient();
  const [index, setIndex] = useState(0);
  const [finishing, setFinishing] = useState(false);
  const last = index === STEPS.length - 1;

  const [failed, setFailed] = useState<unknown>(null);
  const finish = () => {
    setFinishing(true);
    setFailed(null);
    api
      .setOnboarding(true)
      .then((updated) => {
        client.setQueryData(["settings"], updated);
      }, setFailed)
      .finally(() => {
        setFinishing(false);
      });
  };
  const next = () => {
    setIndex(Math.min(index + 1, STEPS.length - 1));
  };

  return (
    <main className="grid min-h-svh place-items-center p-6">
      <div className="w-full max-w-2xl rounded-2xl border border-line bg-raised p-8">
        <div className="flex items-baseline justify-between gap-4">
          <p className="inline-flex items-baseline gap-0.5 text-lg font-medium tracking-[-0.01em]">
            Nexus3d
            <span aria-hidden className="inline-block h-[0.18em] w-[0.55em] rounded-[1px] bg-ember" />
          </p>
          <p className="mono-label text-faint">
            Setup · step {index + 1} of {STEPS.length}
          </p>
        </div>
        <ol aria-label="Setup steps" className="mt-4 grid grid-cols-4 gap-2">
          {STEPS.map((label, i) => (
            <li key={label} aria-current={i === index ? "step" : undefined}>
              <span className={`block h-1 rounded-full ${i <= index ? "bg-ember" : "bg-line"}`} />
              <span className={`mono-label mt-1.5 block ${i === index ? "text-fg" : "text-faint"}`}>{label}</span>
            </li>
          ))}
        </ol>
        <div className="mt-8">
          {index === 0 ? (
            <WelcomeStep settings={settings} onNext={next} onImported={finish} />
          ) : index === 1 ? (
            <WatchStep settings={settings} onNext={next} />
          ) : index === 2 ? (
            <AiStep settings={settings} onNext={next} />
          ) : (
            <DoneStep settings={settings} onFinish={finish} finishing={finishing} />
          )}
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
            {!last ? (
              <button type="button" disabled={finishing} onClick={finish} className="mono-label text-faint hover:text-fg">
                Skip setup
              </button>
            ) : null}
            {!last ? (
              <button
                type="button"
                onClick={next}
                className="mono-label rounded-md border border-line px-3 py-1.5 text-muted hover:border-line-strong hover:text-fg"
              >
                {index === 2 && !(settings.ai.pinned && !settings.ai.enabled) ? "Skip AI" : "Next"}
              </button>
            ) : null}
          </div>
        </div>
        {failed ? <p role="alert" className="mt-4 text-sm text-down">{errorText(failed)}</p> : null}
        <p className="mt-4 text-sm text-faint">Everything here can be changed later in the console or under Settings.</p>
      </div>
    </main>
  );
}
