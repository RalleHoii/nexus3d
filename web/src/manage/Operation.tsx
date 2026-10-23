import type { ProposalOperation } from "../api/client";

/** One operation of a proposal as the server checked it (ADR 0024). */
export function Operation({ operation }: { operation: ProposalOperation }) {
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
