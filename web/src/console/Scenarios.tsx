import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { api, type Scenario } from "../api/client";
import { useScenarios, useSources, useTopology } from "../api/queries";
import { errorText, inputClass } from "../settings/save";
import { Dialog } from "../ui/Dialog";
import { type Draft, key, MAX_SCENARIOS, MAX_STEPS, reference, type Status, type StepDraft, toDraft, toScenario } from "./rehearse";

/** Edit the rehearsal scenarios (ADR 0028): what fails when, simulated. */
export function ScenarioEditor({ onClose }: { onClose: () => void }) {
  const scenarios = useScenarios(true);
  if (!scenarios.data) {
    return (
      <Dialog label="Scenarios" onClose={onClose}>
        <p className="text-sm text-muted">
          {scenarios.isError ? "Could not load the scenarios." : "Loading scenarios…"}
        </p>
      </Dialog>
    );
  }
  return <Editor initial={scenarios.data} onClose={onClose} />;
}

function Editor({ initial, onClose }: { initial: Scenario[]; onClose: () => void }) {
  const client = useQueryClient();
  const [drafts, setDrafts] = useState(() => initial.map(toDraft));
  const [current, setCurrent] = useState<number | null>(drafts[0]?.key ?? null);
  const [problem, setProblem] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  /** Closing with unsaved changes asks once: closing again discards them. */
  const close = () => {
    if (touched && !discarding) {
      setDiscarding(true);
      setProblem("Unsaved changes. Close again to discard them, or save.");
      return;
    }
    onClose();
  };
  const topology = useTopology().data;
  const sources = useSources().data;
  const options = useMemo(() => {
    const byId = new Map((sources ?? []).map((s) => [s.id, s]));
    return (topology?.resources ?? [])
      .flatMap((r) => {
        const ref = reference(r, byId);
        return ref ? [{ ref, label: r.zone ? `${r.name} (${r.zone})` : r.name }] : [];
      })
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [topology, sources]);
  const save = useMutation({
    mutationFn: api.setScenarios,
    onSuccess: (saved) => {
      client.setQueryData(["scenarios"], saved);
      onClose();
    },
    onError: (error) => {
      setProblem(errorText(error));
    },
  });

  const draft = drafts.find((d) => d.key === current);
  const update = (change: Partial<Draft>) => {
    setTouched(true);
    setDrafts((all) => all.map((d) => (d.key === current ? { ...d, ...change } : d)));
  };
  const updateStep = (stepKey: number, change: Partial<StepDraft>) => {
    if (!draft) return;
    update({ steps: draft.steps.map((s) => (s.key === stepKey ? { ...s, ...change } : s)) });
  };
  const add = () => {
    let n = drafts.length + 1;
    while (drafts.some((d) => d.name === `scenario-${String(n)}`)) n++;
    const fresh: Draft = {
      key: key(),
      name: `scenario-${String(n)}`,
      title: `Scenario ${String(n)}`,
      description: "",
      minutes: "10",
      duration: 600,
      steps: [{ key: key(), at: "0", resource: options[0]?.ref ?? "", status: "down", detail: "" }],
    };
    setTouched(true);
    setDrafts((all) => [...all, fresh]);
    setCurrent(fresh.key);
  };
  const submit = () => {
    const out: Scenario[] = [];
    for (const d of drafts) {
      const s = toScenario(d);
      if (typeof s === "string") {
        setCurrent(d.key);
        setProblem(s);
        return;
      }
      out.push(s);
    }
    const names = out.map((s) => s.name);
    if (new Set(names).size !== names.length) {
      setProblem("Every scenario needs its own name.");
      return;
    }
    setProblem(null);
    save.mutate(out);
  };

  return (
    <Dialog label="Scenarios" onClose={close} className="max-w-4xl">
      <div className="flex max-h-[80svh] flex-col">
        <h2 className="text-base font-medium">Scenarios</h2>
        <p className="mt-1 text-sm text-muted">
          A scenario lets resources fail one after another, simulated, to rehearse what follows.
          At its end, or on Stop, everything it set is cleared. Nothing real is touched.
        </p>
        <div className="mt-4 flex min-h-0 flex-1 gap-4">
          <nav aria-label="Scenario list" className="flex w-48 shrink-0 flex-col gap-1">
            {drafts.map((d) => (
              <button
                key={d.key}
                type="button"
                aria-current={d.key === current}
                onClick={() => {
                  setCurrent(d.key);
                }}
                className="truncate rounded-md px-2 py-1.5 text-left text-sm hover:bg-elev aria-[current=true]:bg-elev"
              >
                {d.title || d.name || "Untitled"}
              </button>
            ))}
            <button
              type="button"
              disabled={drafts.length >= MAX_SCENARIOS}
              onClick={add}
              className="mono-label mt-1 rounded-md border border-line px-2 py-1.5 text-muted hover:text-fg disabled:opacity-40"
            >
              New scenario
            </button>
          </nav>
          <div className="min-h-0 min-w-0 flex-1 overflow-y-auto pr-1">
            {draft ? (
              <ScenarioForm
                draft={draft}
                options={options}
                update={update}
                updateStep={updateStep}
                remove={() => {
                  setTouched(true);
                  const rest = drafts.filter((d) => d.key !== draft.key);
                  setDrafts(rest);
                  setCurrent(rest[0]?.key ?? null);
                }}
              />
            ) : (
              <p className="text-sm text-muted">No scenarios. Add one to rehearse a chain of failures.</p>
            )}
          </div>
        </div>
        {problem ? (
          <p role="alert" className="mt-3 text-sm text-down">
            {problem}
          </p>
        ) : null}
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" onClick={close} className="mono-label rounded-md px-3 py-1.5 text-muted hover:text-fg">
            Cancel
          </button>
          <button
            type="button"
            disabled={save.isPending}
            onClick={submit}
            className="mono-label rounded-md border border-line-strong bg-elev px-3 py-1.5 hover:text-fg disabled:opacity-60"
          >
            Save scenarios
          </button>
        </div>
      </div>
    </Dialog>
  );
}

function ScenarioForm({
  draft,
  options,
  update,
  updateStep,
  remove,
}: {
  draft: Draft;
  options: { ref: string; label: string }[];
  update: (change: Partial<Draft>) => void;
  updateStep: (key: number, change: Partial<StepDraft>) => void;
  remove: () => void;
}) {
  const known = new Set(options.map((o) => o.ref));
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-[1fr_1fr_8rem] gap-3">
        <label className="block text-sm">
          <span className="mono-label text-faint">Title</span>
          <input
            className={inputClass}
            value={draft.title}
            maxLength={100}
            onChange={(e) => {
              update({ title: e.target.value });
            }}
          />
        </label>
        <label className="block text-sm">
          <span className="mono-label text-faint">Name</span>
          <input
            className={`${inputClass} font-mono`}
            value={draft.name}
            maxLength={63}
            onChange={(e) => {
              update({ name: e.target.value });
            }}
          />
        </label>
        <label className="block text-sm">
          <span className="mono-label text-faint">Minutes</span>
          <input
            className={inputClass}
            type="number"
            min={1}
            max={60}
            value={draft.minutes}
            onChange={(e) => {
              update({ minutes: e.target.value });
            }}
          />
        </label>
      </div>
      <label className="block text-sm">
        <span className="mono-label text-faint">Description</span>
        <input
          className={inputClass}
          value={draft.description}
          maxLength={300}
          onChange={(e) => {
            update({ description: e.target.value });
          }}
        />
      </label>
      <table className="w-full text-sm" aria-label="Steps">
        <thead>
          <tr className="mono-label text-left text-faint">
            <th className="w-24 pb-1 font-normal">After (s)</th>
            <th className="pb-1 font-normal">Resource</th>
            <th className="w-32 pb-1 font-normal">Becomes</th>
            <th className="pb-1 font-normal">Note</th>
            <th className="w-8" />
          </tr>
        </thead>
        <tbody>
          {draft.steps.map((s, n) => (
            <tr key={s.key}>
              <td className="pr-2 pb-1.5">
                <input
                  aria-label={`Step ${String(n + 1)}: after seconds`}
                  className={inputClass}
                  type="number"
                  min={0}
                  value={s.at}
                  onChange={(e) => {
                    updateStep(s.key, { at: e.target.value });
                  }}
                />
              </td>
              <td className="pr-2 pb-1.5">
                <select
                  aria-label={`Step ${String(n + 1)}: resource`}
                  className={inputClass}
                  value={s.resource}
                  onChange={(e) => {
                    updateStep(s.key, { resource: e.target.value });
                  }}
                >
                  {s.resource && !known.has(s.resource) ? (
                    <option value={s.resource}>{s.resource} (not in the inventory)</option>
                  ) : null}
                  {s.resource ? null : <option value="">Pick a resource</option>}
                  {options.map((o) => (
                    <option key={o.ref} value={o.ref}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </td>
              <td className="pr-2 pb-1.5">
                <select
                  aria-label={`Step ${String(n + 1)}: becomes`}
                  className={inputClass}
                  value={s.status}
                  onChange={(e) => {
                    updateStep(s.key, { status: e.target.value as Status });
                  }}
                >
                  <option value="down">down</option>
                  <option value="degraded">degraded</option>
                  <option value="healthy">healthy again</option>
                </select>
              </td>
              <td className="pr-2 pb-1.5">
                <input
                  aria-label={`Step ${String(n + 1)}: note`}
                  className={inputClass}
                  value={s.detail}
                  maxLength={200}
                  onChange={(e) => {
                    updateStep(s.key, { detail: e.target.value });
                  }}
                />
              </td>
              <td className="pb-1.5">
                <button
                  type="button"
                  aria-label={`Remove step ${String(n + 1)}`}
                  onClick={() => {
                    update({ steps: draft.steps.filter((x) => x.key !== s.key) });
                  }}
                  className="px-1 text-muted hover:text-down"
                >
                  ×
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex justify-between">
        <button
          type="button"
          disabled={draft.steps.length >= MAX_STEPS}
          onClick={() => {
            const last = draft.steps[draft.steps.length - 1];
            update({
              steps: [
                ...draft.steps,
                {
                  key: key(),
                  at: String(last ? Number(last.at) + 60 : 0),
                  resource: options[0]?.ref ?? "",
                  status: "down",
                  detail: "",
                },
              ],
            });
          }}
          className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:text-fg disabled:opacity-40"
        >
          Add step
        </button>
        <button type="button" onClick={remove} className="mono-label px-2 py-1 text-muted hover:text-down">
          Delete scenario
        </button>
      </div>
    </div>
  );
}
