import { useEffect, useRef } from "react";

import type { Evidence } from "../api/client";
import { localTime } from "../ui/time";

/** Raw evidence as stored: untrusted content shown as escaped, pretty-printed JSON. */
export function EvidenceDialog({ evidence, onClose }: { evidence: Evidence; onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // Return focus to the evidence chip that opened the dialog.
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    close.current?.focus();
    return () => {
      opener?.focus();
    };
  }, []);

  return (
    <div
      role="dialog"
      aria-modal="true"
      // Clicks on text inside keep the focus in the dialog, so Tab stays trapped.
      tabIndex={-1}
      aria-label={`Evidence ${evidence.tool}`}
      className="fixed inset-0 z-50 grid place-items-center bg-bg/70 p-6"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
        } else if (event.key === "Tab") {
          // The close button is the only control: keep focus inside the dialog.
          event.preventDefault();
          close.current?.focus();
        }
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[85svh] w-full max-w-3xl flex-col rounded-xl border border-line-strong bg-raised shadow-[0_40px_80px_-30px_rgb(0_0_0/0.9)]">
        <div className="flex items-start justify-between gap-4 border-b border-line p-4">
          <div>
            <p className="mono-label text-faint">Evidence · {evidence.tool}</p>
            <h2 className="mt-1 text-lg font-medium">{evidence.resource_name ?? evidence.resource_id}</h2>
          </div>
          <button
            ref={close}
            type="button"
            onClick={onClose}
            aria-label="Close evidence"
            className="rounded p-1 text-muted hover:bg-elev hover:text-fg"
          >
            ✕
          </button>
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 border-b border-line p-4 font-mono text-xs">
          <dt className="text-faint">source</dt>
          <dd>{evidence.source}</dd>
          <dt className="text-faint">observed</dt>
          <dd>{evidence.observed_at ? localTime(evidence.observed_at) : "—"}</dd>
          <dt className="text-faint">collected</dt>
          <dd>{localTime(evidence.collected_at)}</dd>
          <dt className="text-faint">sha256</dt>
          <dd className="break-all">{evidence.content_sha256}</dd>
          <dt className="text-faint">processing</dt>
          <dd>
            {evidence.redactions > 0 ? `${String(evidence.redactions)} value(s) redacted` : "nothing redacted"}
            {evidence.truncated && " · truncated to the size limit"}
          </dd>
        </dl>
        <pre className="min-h-0 flex-1 overflow-auto p-4 font-mono text-xs leading-relaxed text-muted">
          {JSON.stringify(evidence.content, null, 2)}
        </pre>
      </div>
    </div>
  );
}
