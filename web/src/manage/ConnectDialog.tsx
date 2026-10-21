import { useState } from "react";

import type { Resource } from "../api/client";
import { errorText } from "../settings/save";
import { TYPE_LABEL } from "../topology/vocabulary";
import { Dialog } from "../ui/Dialog";
import { HAND_RELATIONS, type HandRelation, RELATION_LABEL, suggestRelation } from "./relations";

/**
 * The last step of connecting two resources, from a menu, a drag in 3D or the
 * palette: the fitting type is preselected, Enter connects.
 */
export function ConnectDialog({ from, to, onConnect, onClose }: {
  from: Resource;
  to: Resource;
  onConnect: (type: HandRelation) => Promise<void>;
  onClose: () => void;
}) {
  const [type, setType] = useState<HandRelation>(() => suggestRelation(from.type, to.type));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  return (
    <Dialog label="Connect" onClose={onClose} className="max-w-md">
      <form
        className="space-y-4 p-5"
        onKeyDown={(event) => {
          // Enter on the chosen type connects, as in a text field.
          if (event.key === "Enter" && event.target instanceof HTMLInputElement && event.target.type === "radio") {
            event.preventDefault();
            event.currentTarget.requestSubmit();
          }
        }}
        onSubmit={(event) => {
          event.preventDefault();
          setBusy(true);
          setError(null);
          onConnect(type).then(onClose, (e: unknown) => {
            setBusy(false);
            setError(e);
          });
        }}
      >
        <h2 className="text-lg font-medium tracking-[-0.01em]">Connect</h2>
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <span className="rounded border border-line px-2 py-0.5">
            {from.name} <span className="mono-label text-faint">{TYPE_LABEL[from.type]}</span>
          </span>
          <span aria-hidden className="text-faint">
            →
          </span>
          <span className="rounded border border-line px-2 py-0.5">
            {to.name} <span className="mono-label text-faint">{TYPE_LABEL[to.type]}</span>
          </span>
        </p>
        <fieldset className="space-y-1.5">
          <legend className="mono-label mb-1 text-faint">How are they related?</legend>
          {HAND_RELATIONS.map((kind) => (
            <label
              key={kind}
              className="flex cursor-pointer items-start gap-3 rounded-md border border-line p-2.5 hover:border-line-strong has-[:checked]:border-ember has-[:checked]:bg-ember/5"
            >
              <input
                type="radio"
                name="relation"
                value={kind}
                checked={type === kind}
                data-autofocus={type === kind ? true : undefined}
                onChange={() => {
                  setType(kind);
                }}
                className="mt-1 accent-[var(--ember)]"
              />
              <span>
                <span className="block text-sm text-fg">
                  {from.name} {RELATION_LABEL[kind].label.toLowerCase()} {to.name}
                </span>
                <span className="block text-xs text-faint">{RELATION_LABEL[kind].hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {type === "runs_on" ? (
          <p className="text-xs text-faint">A resource runs on one host: this replaces where it ran before.</p>
        ) : null}
        {error ? (
          <p role="alert" className="text-sm text-down">
            {errorText(error)}
          </p>
        ) : null}
        <div className="flex items-center gap-2">
          <button
            type="submit"
            disabled={busy}
            className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60"
          >
            {busy ? "Connecting…" : "Connect"}
          </button>
          <button type="button" onClick={onClose} className="mono-label px-3 py-1.5 text-muted hover:text-fg">
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}
