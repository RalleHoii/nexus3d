import type { WhatIf } from "../api/client";
import { useRehearsal, useRehearsalControl } from "../api/queries";
import { useCan } from "../auth/session";
import { useToasts } from "../manage/toast";
import { errorText } from "../settings/save";
import { affectedText } from "./rehearse";

/**
 * What depends on a resource, highlighted in the views (ADR 0028). It only reads the
 * dependency graph; operators can rehearse the failure from here, simulated.
 */
export function WhatIfBanner({
  name,
  whatIf,
  failed,
  onClose,
}: {
  name: string;
  whatIf: WhatIf | undefined;
  failed: boolean;
  onClose: () => void;
}) {
  const can = useCan();
  const rehearsal = useRehearsal().data;
  const { failure } = useRehearsalControl();
  const toasts = useToasts();
  const count = whatIf?.affected.length ?? 0;

  return (
    <div role="status" aria-label="What if" className="flex items-center gap-3 border-b border-down/30 bg-down/10 px-4 py-2 text-sm">
      <span className="min-w-0">
        {failed ? (
          <>Could not work out what depends on {name}.</>
        ) : !whatIf ? (
          <>Working out what depends on {name}…</>
        ) : count === 0 ? (
          <>
            If <strong className="font-medium">{name}</strong> fails, nothing else is affected as far as its
            relations tell.
          </>
        ) : (
          <>
            If <strong className="font-medium">{name}</strong> fails, {whatIf.truncated ? "more than " : ""}
            {String(count)} {count === 1 ? "resource depends" : "resources depend"} on it: {affectedText(whatIf)}.
          </>
        )}
      </span>
      {/* Only where rehearsals are available (with the simulation) and none runs. */}
      {can.change && whatIf && rehearsal && !rehearsal.running ? (
        <button
          type="button"
          disabled={failure.isPending}
          onClick={() => {
            failure.mutate(
              { id: whatIf.resource_id },
              {
                onSuccess: () => {
                  toasts.show({ message: `Rehearsing a failure of ${name} for 10 minutes. Nothing real is touched.` });
                },
                onError: (error) => {
                  toasts.show({ message: errorText(error), tone: "error" });
                },
              },
            );
          }}
          className="mono-label ml-auto shrink-0 rounded-md border border-line px-2.5 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-60"
        >
          Rehearse this failure
        </button>
      ) : null}
      <button
        type="button"
        onClick={onClose}
        className={`mono-label shrink-0 text-muted hover:text-fg ${can.change && whatIf && rehearsal && !rehearsal.running ? "" : "ml-auto"}`}
      >
        Close
      </button>
    </div>
  );
}
