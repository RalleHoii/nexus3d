import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { errorText } from "../settings/save";
import { MOD } from "../ui/keys";
import { ToastContext, type ToastInput, type Toasts } from "./toast";

interface Shown extends ToastInput {
  id: number;
}

const VISIBLE_MS = { plain: 5000, action: 10000 };
const MAX_SHOWN = 4;

/** At most MAX_SHOWN; the oldest without an action makes room first, so an "Undo" is
 * not dropped by a later message. */
function fit(list: Shown[]): Shown[] {
  const out = [...list];
  while (out.length > MAX_SHOWN) {
    const plain = out.findIndex((t) => !t.action);
    out.splice(plain >= 0 ? plain : 0, 1);
  }
  return out;
}

function ToastItem({ toast, onClose, onAction }: {
  toast: Shown;
  onClose: (id: number) => void;
  onAction: (toast: Shown) => void;
}) {
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    if (paused) return;
    const timer = setTimeout(() => {
      onClose(toast.id);
    }, toast.action ? VISIBLE_MS.action : VISIBLE_MS.plain);
    return () => {
      clearTimeout(timer);
    };
  }, [paused, toast, onClose]);
  const tone =
    toast.tone === "error" ? "border-down/60" : toast.tone === "success" ? "border-healthy/50" : "border-line-strong";
  return (
    <li
      onMouseEnter={() => {
        setPaused(true);
      }}
      onMouseLeave={() => {
        setPaused(false);
      }}
      onFocus={() => {
        setPaused(true);
      }}
      onBlur={() => {
        setPaused(false);
      }}
      className={`toast-in pointer-events-auto flex min-w-[18rem] max-w-md items-center gap-3 rounded-lg border bg-elev px-4 py-2.5 text-sm shadow-[0_20px_40px_-20px_rgb(0_0_0/0.9)] ${tone}`}
    >
      <span className="min-w-0 flex-1">{toast.message}</span>
      {toast.action ? (
        <button
          type="button"
          onClick={() => {
            onAction(toast);
          }}
          className="mono-label rounded-md border border-line-strong px-2 py-1 text-fg hover:border-ember"
        >
          {toast.action.label}
          {toast.action.label === "Undo" ? <kbd aria-hidden className="ml-1.5 font-mono text-faint">{MOD}Z</kbd> : null}
        </button>
      ) : null}
      <button
        type="button"
        aria-label="Dismiss"
        onClick={() => {
          onClose(toast.id);
        }}
        className="text-faint hover:text-fg"
      >
        ✕
      </button>
    </li>
  );
}

/** One place for success, error and "Undo" messages (M7c). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState<Shown[]>([]);
  const next = useRef(1);
  const latest = useRef<Shown[]>([]);
  useEffect(() => {
    latest.current = shown;
  }, [shown]);

  const close = useCallback((id: number) => {
    setShown((list) => list.filter((t) => t.id !== id));
  }, []);

  const show = useCallback((toast: ToastInput) => {
    const id = next.current++;
    setShown((list) => fit([...list, { ...toast, id }]));
    return id;
  }, []);

  const update = useCallback((id: number, toast: Partial<ToastInput>) => {
    setShown((list) => list.map((t) => (t.id === id ? { ...t, ...toast } : t)));
  }, []);

  const runAction = useCallback(
    (toast: Shown) => {
      close(toast.id);
      void toast.action
        ?.run()
        ?.catch((error: unknown) => {
          show({ message: errorText(error), tone: "error" });
        });
    },
    [close, show],
  );

  const undo = useCallback(() => {
    const target = [...latest.current].reverse().find((t) => t.action?.label === "Undo");
    if (!target) return false;
    runAction(target);
    return true;
  }, [runAction]);

  const value = useMemo<Toasts>(() => ({ show, update, dismiss: close, undo }), [show, update, close, undo]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <section aria-label="Notifications" className="pointer-events-none fixed inset-x-0 bottom-6 z-[70] flex flex-col items-center gap-2 px-4">
        {/* Live regions exist before their messages, so screen readers announce them;
            errors interrupt, everything else waits. */}
        <div role="alert">
          <ol aria-label="Errors" className="flex flex-col items-center gap-2">
            {shown.filter((t) => t.tone === "error").map((toast) => (
              <ToastItem key={toast.id} toast={toast} onClose={close} onAction={runAction} />
            ))}
          </ol>
        </div>
        <div role="status">
          <ol aria-label="Messages" className="flex flex-col items-center gap-2">
            {shown.filter((t) => t.tone !== "error").map((toast) => (
              <ToastItem key={toast.id} toast={toast} onClose={close} onAction={runAction} />
            ))}
          </ol>
        </div>
      </section>
    </ToastContext.Provider>
  );
}
