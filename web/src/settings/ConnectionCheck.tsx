import { useMutation } from "@tanstack/react-query";

import { api } from "../api/client";
import { failureText } from "../chat/failures";
import { errorText } from "./save";

/** Settings → AI: one small request to the saved provider, and what it answered. */
export function ConnectionCheck() {
  const check = useMutation({ mutationFn: api.testAssistant });
  const result = check.data;
  return (
    <div className="mt-6 rounded-md border border-line p-3">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={check.isPending}
          onClick={() => {
            check.mutate();
          }}
          className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40"
        >
          {check.isPending ? "Testing…" : "Test the connection"}
        </button>
        <span className="text-xs text-faint">
          Sends one short request with the saved settings, nothing about your infrastructure.
        </span>
      </div>
      <div role="status" className="mt-2 text-sm">
        {check.error ? <p className="text-down">{errorText(check.error)}</p> : null}
        {result?.ok ? (
          <p className="text-healthy">
            Works: {result.model} at {result.endpoint} answered in {result.seconds} s (
            {(result.input_tokens + result.output_tokens).toLocaleString()} tokens).
          </p>
        ) : null}
        {result && !result.ok ? (
          <div className="space-y-1">
            <p className="text-down">Does not work: {failureText(result.failure)}.</p>
            {result.detail ? (
              <p className="break-words font-mono text-xs text-muted">
                {/* The provider's words: untrusted text, shown as text. */}
                {result.detail}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
