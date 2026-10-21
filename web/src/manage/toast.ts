import { createContext, useContext } from "react";

export interface ToastAction {
  label: string;
  /** Runs once; the toast closes when it starts. */
  run: () => Promise<unknown> | undefined;
}

export interface ToastInput {
  message: string;
  tone?: "info" | "success" | "error";
  /** E.g. "Undo"; also reachable with Ctrl/Cmd+Z while the toast is shown. */
  action?: ToastAction;
}

export interface Toasts {
  /** Returns the toast's id for `update` and `dismiss`. */
  show: (toast: ToastInput) => number;
  update: (id: number, toast: Partial<ToastInput>) => void;
  dismiss: (id: number) => void;
  /** Runs the action of the newest toast that offers "Undo"; false if there is none. */
  undo: () => boolean;
}

export const ToastContext = createContext<Toasts | null>(null);

export function useToasts(): Toasts {
  const toasts = useContext(ToastContext);
  if (!toasts) throw new Error("useToasts outside of ToastProvider");
  return toasts;
}
