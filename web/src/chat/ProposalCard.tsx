import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { reload } from "../api/refresh";
import { Operation } from "../manage/Operation";
import { errorText } from "../settings/save";

const CHANGED = ["settings", "sources", "topology", "resource", "zones"];
const SETTLE_MS = [1500, 4000, 9000];

const small = "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";
const primary = "rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60";

/**
 * Changes an answer proposes (ADR 0024 in the chat, ADR 0026): what the server accepts
 * and why it refuses the rest. Nothing is written until the person applies it.
 */
export function ProposalCard({ proposalId }: { proposalId: string }) {
  const client = useQueryClient();
  const key = ["proposal", proposalId];
  const proposal = useQuery({ queryKey: key, queryFn: () => api.proposal(proposalId) });
  const settle = () => {
    reload(client, CHANGED);
    for (const ms of SETTLE_MS) setTimeout(() => { reload(client, CHANGED); }, ms);
  };
  const act = useMutation({
    mutationFn: (what: "apply" | "undo") =>
      what === "apply" ? api.applyProposal(proposalId) : api.undoProposal(proposalId),
    onSuccess: (next) => {
      client.setQueryData(key, next);
      settle();
    },
    // Refused (e.g. the inventory changed): show the proposal as it is now.
    onError: () => {
      void client.invalidateQueries({ queryKey: key });
    },
  });
  const p = proposal.data;
  if (!p) {
    return proposal.isError ? <p className="text-xs text-down">{errorText(proposal.error)}</p> : null;
  }
  const accepted = p.operations.filter((o) => o.accepted).length;
  return (
    <section aria-label="Proposed changes" className="rounded-lg border border-line bg-bg/60 p-3">
      <h3 className="mono-label text-faint">
        Proposed changes · {accepted} of {p.operations.length} accepted
      </h3>
      <ul className="mt-1 divide-y divide-line">
        {p.operations.map((o, i) => (
          <Operation key={i} operation={o} />
        ))}
      </ul>
      {p.notes.length ? (
        <div className="mt-2 text-xs text-muted">
          <p className="mono-label text-faint">The model&apos;s notes</p>
          {p.notes.map((n, i) => (
            <p key={i} className="break-words">
              {n}
            </p>
          ))}
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        {p.state === "open" && !p.stale ? (
          <button
            type="button"
            className={primary}
            disabled={act.isPending || accepted === 0}
            onClick={() => { act.mutate("apply"); }}
          >
            {accepted === 1 ? "Apply 1 change" : `Apply ${String(accepted)} changes`}
          </button>
        ) : null}
        {p.state === "open" && p.stale ? (
          <span role="status" className="text-muted">The inventory changed since, or the proposal is over an hour old: ask again.</span>
        ) : null}
        {p.state === "applied" ? (
          <>
            <span role="status" className="text-healthy">Applied.</span>
            <button type="button" className={small} disabled={act.isPending} onClick={() => { act.mutate("undo"); }}>
              Undo
            </button>
          </>
        ) : null}
        {p.state === "undone" ? <span role="status" className="text-muted">Taken back.</span> : null}
        {p.kept.length ? <span className="text-xs text-muted">Kept: {p.kept.join(", ")} (changed since or still needed).</span> : null}
      </div>
      {act.error ? (
        <p role="alert" className="mt-1 text-sm text-down">
          {errorText(act.error)}
        </p>
      ) : null}
    </section>
  );
}
