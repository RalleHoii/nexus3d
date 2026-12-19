import { useRef, useState } from "react";

import type { Endpoint } from "../api/client";
import { errorText, inputClass } from "../settings/save";
import { useAutofocus } from "../ui/useAutofocus";
import { type Expect, ExpectedStatus } from "./ExpectedStatus";

const LABEL = "mono-label text-faint";

/** Address and name of a website the console checks (HTTP, DNS, TLS). */
export function WebsiteForm({ label, value, submitLabel, busy = false, error = null, onSubmit, onCancel }: {
  label: string;
  value?: Endpoint;
  submitLabel: string;
  busy?: boolean;
  error?: unknown;
  /** `name` is empty when left to the server (host and path of the URL). */
  onSubmit: (website: { url: string; name: string; zone: string | null; expect_status: Expect }) => void;
  onCancel: () => void;
}) {
  const form = useRef<HTMLFormElement>(null);
  useAutofocus(form);
  const [url, setUrl] = useState(value?.url ?? "");
  const [name, setName] = useState(value?.name ?? "");
  const [zone, setZone] = useState(value?.zone ?? "");
  const [expect, setExpect] = useState<Expect>(value?.expect_status ?? []);
  const [expectError, setExpectError] = useState<string | null>(null);
  return (
    <form
      ref={form}
      aria-label={label}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (expectError) return;
        onSubmit({ url: url.trim(), name: name.trim(), zone: zone.trim() || null, expect_status: expect });
      }}
    >
      <label className="block">
        <span className={LABEL}>Address</span>
        <input
          aria-label="URL"
          type="url"
          required
          data-autofocus
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
          }}
          placeholder="https://shop.example/health"
          className={`mt-1 font-mono ${inputClass}`}
        />
        <span className="mt-1 block text-xs text-faint">
          Checked with every sync: the HTTP status, and for a host name its DNS and for https its certificate. The page itself is never read.
        </span>
      </label>
      <div className="grid grid-cols-2 gap-3">
        <label className="block">
          <span className={LABEL}>Name (optional)</span>
          <input
            aria-label="Website name"
            maxLength={200}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
            }}
            placeholder="from the address"
            className={`mt-1 ${inputClass}`}
          />
        </label>
        {value ? (
          <label className="block">
            <span className={LABEL}>Zone (optional)</span>
            <input
              aria-label="Zone"
              maxLength={100}
              value={zone}
              onChange={(e) => {
                setZone(e.target.value);
              }}
              placeholder="the source's zone"
              className={`mt-1 ${inputClass}`}
            />
          </label>
        ) : null}
      </div>
      <ExpectedStatus value={expect} onChange={setExpect} onError={setExpectError} />
      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <button type="submit" disabled={busy || expectError !== null} className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60">
          {busy ? "Saving…" : submitLabel}
        </button>
        <button type="button" onClick={onCancel} className="mono-label px-3 py-1.5 text-muted hover:text-fg">
          Cancel
        </button>
      </div>
    </form>
  );
}
