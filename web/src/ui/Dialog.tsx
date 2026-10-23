import { type ReactNode, useEffect, useRef } from "react";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A modal dialog: focus moves in (to `[data-autofocus]` or the first control), stays
 * in while it is open, and returns to where it was. Escape and a click outside close.
 */
export function Dialog({ label, onClose, children, className = "max-w-xl", align = "center" }: {
  label: string;
  onClose: () => void;
  children: ReactNode;
  className?: string;
  /** "top" for a command palette. */
  align?: "center" | "top";
}) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const root = panel.current;
    const first = root?.querySelector<HTMLElement>("[data-autofocus]") ?? root?.querySelector<HTMLElement>(FOCUSABLE);
    first?.focus();
    return () => {
      if (opener?.isConnected) opener.focus();
    };
  }, []);
  // A control that gets disabled while it works (a Save button) drops the focus to the
  // page: Escape still closes the topmost dialog, and the next Tab goes back in.
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const outside = document.activeElement === null || document.activeElement === document.body;
      const dialogs = document.querySelectorAll('[aria-modal="true"]');
      const topmost = dialogs[dialogs.length - 1] === panel.current?.parentElement;
      if (!outside || !topmost) return;
      if (event.key === "Escape") {
        event.stopPropagation();
        close.current();
      } else if (event.key === "Tab" && panel.current) {
        event.preventDefault();
        panel.current.querySelector<HTMLElement>(FOCUSABLE)?.focus();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
    };
  }, []);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={label}
      className={`fixed inset-0 z-50 flex justify-center bg-bg/70 p-6 ${align === "top" ? "items-start pt-[12svh]" : "items-center"}`}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
          return;
        }
        if (event.key !== "Tab" || !panel.current) return;
        const items = [...panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
        const first = items[0];
        const last = items[items.length - 1];
        if (!first || !last) return;
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panel}
        className={`pop-in flex max-h-[85svh] w-full flex-col overflow-hidden rounded-xl border border-line-strong bg-raised shadow-[0_40px_80px_-30px_rgb(0_0_0/0.9)] ${className}`}
      >
        {children}
      </div>
    </div>
  );
}
