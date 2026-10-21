import type { ReactNode } from "react";

import type { ConsoleSettings } from "../api/client";
import { errorText, inputClass } from "./save";

export interface PanelProps {
  settings: ConsoleSettings;
  /** Label of the primary button, e.g. "Save" or "Save and continue". */
  submitLabel: string;
  onSaved?: () => void;
}

export function Panel({ title, intro, children }: { title: string; intro: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h2 className="text-xl font-medium tracking-[-0.02em]">{title}</h2>
      <div className="mt-2 text-sm text-muted">{intro}</div>
      <div className="mt-5">{children}</div>
    </section>
  );
}

export function Pinned({ what }: { what: string }) {
  return (
    <p className="rounded-md border border-line bg-bg p-3 text-sm text-muted">
      Fixed by the server's configuration ({what}). Change it there.
    </p>
  );
}

export function Submit({ label, busy, error, saved, disabled = false, hint }: {
  label: string;
  busy: boolean;
  error: unknown;
  saved: boolean;
  disabled?: boolean;
  /** Shown instead of the result while the button is disabled. */
  hint?: string;
}) {
  return (
    <div className="mt-5 flex items-center gap-3">
      <button
        type="submit"
        disabled={busy || disabled}
        className="rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60"
      >
        {busy ? "Saving…" : label}
      </button>
      {disabled && hint ? <span className="text-sm text-faint">{hint}</span> : null}
      {saved && !busy && !error && !disabled ? <span className="mono-label text-healthy">Saved</span> : null}
      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
    </div>
  );
}

export function TextField({ label, ...input }: { label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      <span className="mono-label text-faint">{label}</span>
      <input {...input} className={`mt-1 ${inputClass}`} />
    </label>
  );
}

export function Choice({ name, checked, onChange, label, hint }: {
  name: string;
  checked: boolean;
  onChange: () => void;
  label: string;
  hint?: string;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-md border border-line p-3 has-checked:border-ember">
      <input type="radio" name={name} checked={checked} onChange={onChange} className="mt-1 accent-[var(--ember)]" />
      <span>
        <span className="text-sm text-fg">{label}</span>
        {hint ? <span className="mt-0.5 block text-sm text-muted">{hint}</span> : null}
      </span>
    </label>
  );
}

// --- Demo ---
