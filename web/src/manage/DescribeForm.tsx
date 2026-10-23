import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api, type AssistantInfo, type Proposal, type ProposalOperation } from "../api/client";
import { useAssistant } from "../api/queries";
import { reload } from "../api/refresh";
import { errorText, inputClass } from "../settings/save";
import { useToasts } from "./toast";

/** As the server allows (ADR 0024). */
export const MAX_DESCRIPTION = 4000;

// What a proposal changes, loaded again now and while the sync catches up (ADR 0015).
const CHANGED = ["settings", "sources", "topology", "resource", "zones"];
const SETTLE_MS = [1500, 4000, 9000];

const EXAMPLE =
  "A Proxmox host pve at https://192.0.2.10:8006 in the basement with two VMs, vm1 and vm2. " +
  "Docker on vm1 runs nextcloud, which needs the postgres we already have.";

/** What the model receives and where it goes, before anything is sent (ADR 0012, 0024). */
function Disclosure({ info }: { info: AssistantInfo }) {
  return (
    <div className="rounded-lg border border-line p-3 text-xs">
      <p className="text-muted">
        Sends to <span className="font-mono text-fg">{info.endpoint}</span> ({info.provider} · {info.model})
        {info.zero_retention ? ", routed only to providers without data retention" : ""}:
      </p>
      <ul className="mt-1 list-disc space-y-0.5 pl-4 text-faint">
        <li>your description, as you write it</li>
        <li>names, types and zones of the resources you can see, and the zone names</li>
      </ul>
      <p className="mt-2 text-faint">
        Never addresses, attributes, logs or secrets. Nothing changes until you apply the proposal, and the server
        checks every step like a click of yours.
      </p>
    </div>
  );
}

function Operation({ operation }: { operation: ProposalOperation }) {
  return (
    <li className="flex gap-2 py-1.5">
      <span
        aria-hidden="true"
        className={operation.accepted ? "w-4 shrink-0 text-healthy" : "w-4 shrink-0 text-faint"}
      >
        {operation.accepted ? "✓" : "✕"}
      </span>
      <div className="min-w-0">
        <p className={operation.accepted ? "break-words text-sm text-fg" : "break-words text-sm text-faint line-through"}>
          {operation.label}
          <span className="sr-only">{operation.accepted ? " (will be applied)" : " (refused)"}</span>
        </p>
        {operation.reason && <p className="text-xs text-down">Refused: {operation.reason}</p>}
        {operation.notes.map((note) => (
          <p key={note} className="text-xs text-degraded">
            {note}
          </p>
        ))}
      </div>
    </li>
  );
}

/**
 * "Describe (AI)": the AI assistant turns a description into a proposal for the
 * inventory. The preview shows what the server accepts and why it refuses the rest;
 * applying is one change with Undo.
 */
export function DescribeForm({ onCancel, onApplied }: { onCancel: () => void; onApplied: () => void }) {
  const id = useId();
  const assistant = useAssistant();
  const client = useQueryClient();
  const toasts = useToasts();
  const [description, setDescription] = useState("");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [busy, setBusy] = useState<"asking" | "applying" | null>(null);
  const [error, setError] = useState<unknown>(null);

  const info = assistant.data;
  if (assistant.isPending) return <p className="text-sm text-muted">Loading…</p>;
  if (!info?.enabled) {
    return (
      <div className="space-y-2 text-sm text-muted">
        <p>Describe your setup in a few sentences and get a proposal to review: this needs an AI assistant.</p>
        <p className="text-xs text-faint">
          The operator configures one on the server (NEXUS3D_LLM_PROVIDER, see Settings → AI). Until then, add
          resources by hand or from a template.
        </p>
      </div>
    );
  }

  const refresh = () => {
    reload(client, CHANGED);
    for (const ms of SETTLE_MS) setTimeout(() => { reload(client, CHANGED); }, ms);
  };

  const ask = () => {
    setBusy("asking");
    setError(null);
    api.propose(description.trim()).then(
      (next) => {
        setBusy(null);
        setProposal(next);
      },
      (e: unknown) => {
        setBusy(null);
        setError(e);
      },
    );
  };

  const accepted = proposal?.operations.filter((o) => o.accepted).length ?? 0;
  const apply = () => {
    if (!proposal) return;
    setBusy("applying");
    setError(null);
    const proposalId = proposal.id;
    api.applyProposal(proposalId).then(
      () => {
        setBusy(null);
        refresh();
        toasts.show({
          message: `Applied the proposal: ${String(accepted)} ${accepted === 1 ? "change" : "changes"}`,
          tone: "success",
          action: {
            label: "Undo",
            run: () =>
              api.undoProposal(proposalId).then(
                (undone) => {
                  refresh();
                  const { kept } = undone;
                  toasts.show({
                    message: kept.length
                      ? `Took the proposal back; kept ${kept.join(", ")}: changed since or still needed`
                      : "Took the proposal back",
                  });
                },
                (e: unknown) => {
                  toasts.show({ message: errorText(e), tone: "error" });
                },
              ),
          },
        });
        onApplied();
      },
      (e: unknown) => {
        setBusy(null);
        setError(e);
      },
    );
  };

  return (
    <div className="space-y-4">
      <Disclosure info={info} />
      <div>
        <label htmlFor={`${id}-text`} className="mono-label text-faint">
          Describe what to add
        </label>
        <textarea
          id={`${id}-text`}
          value={description}
          maxLength={MAX_DESCRIPTION}
          rows={5}
          placeholder={EXAMPLE}
          onChange={(event) => {
            setDescription(event.target.value);
          }}
          className={`${inputClass} mt-1 resize-y`}
        />
        <p className="mt-1 text-xs text-faint">
          Addresses are used only if you write them here. Existing resources can be named as you see them.
        </p>
      </div>
      {proposal && (
        <section aria-label="Proposal" className="rounded-lg border border-line p-3">
          <h3 className="mono-label text-faint">
            Proposal: {String(accepted)} of {String(proposal.operations.length)} can be applied
          </h3>
          {proposal.operations.length ? (
            <ul className="mt-1 divide-y divide-line">
              {proposal.operations.map((operation, index) => (
                // Labels may repeat; the order is the proposal's.
                <Operation key={index} operation={operation} />
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-muted">The assistant proposed nothing.</p>
          )}
          {proposal.notes.length > 0 && (
            <div className="mt-3 border-t border-line pt-2">
              <p className="mono-label text-faint">Remarks of the assistant</p>
              <ul className="mt-1 space-y-0.5 text-xs text-muted">
                {proposal.notes.map((note) => (
                  <li key={note} className="whitespace-pre-wrap break-words">
                    {note}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="mt-3 text-xs text-faint">
            {proposal.model} · {String(proposal.input_tokens)} tokens in, {String(proposal.output_tokens)} out
          </p>
        </section>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-md px-3 py-2 text-sm text-muted hover:bg-elev hover:text-fg">
          Cancel
        </button>
        <button
          type="button"
          disabled={busy !== null || !description.trim()}
          onClick={ask}
          className={
            proposal
              ? "rounded-md border border-line px-3 py-2 text-sm text-fg hover:border-line-strong disabled:opacity-50"
              : "rounded-md bg-ember px-3 py-2 text-sm text-bg hover:bg-ember/90 disabled:opacity-50"
          }
        >
          {busy === "asking" ? "Asking…" : proposal ? "Ask again" : "Get a proposal"}
        </button>
        {proposal && (
          <button
            type="button"
            disabled={busy !== null || accepted === 0}
            onClick={apply}
            className="rounded-md bg-ember px-3 py-2 text-sm text-bg hover:bg-ember/90 disabled:opacity-50"
          >
            {busy === "applying" ? "Applying…" : `Apply ${String(accepted)} ${accepted === 1 ? "change" : "changes"}`}
          </button>
        )}
      </div>
    </div>
  );
}
