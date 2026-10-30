import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

export interface MenuItem {
  id: string;
  label: string;
  /** Shown on the right, e.g. "E". */
  shortcut?: string;
  disabled?: boolean;
  danger?: boolean;
  onSelect: () => void;
}

export type MenuEntry = MenuItem | "separator";

const EDGE = 8;

/**
 * A context menu at a point (right click) or below a button ("⋯"). Arrow keys, Home,
 * End and the first letter move; Enter or Space choose; Escape, Tab or a click
 * outside close it. Unavailable items stay visible, and `note` says why.
 */
export function Menu({ label, entries, note, at, onClose }: {
  label: string;
  entries: MenuEntry[];
  note?: string | null;
  at: { x: number; y: number };
  onClose: () => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const noteId = useId();
  const items = entries.filter((e): e is MenuItem => e !== "separator");
  const [active, setActive] = useState(() => Math.max(0, items.findIndex((i) => !i.disabled)));
  const [position, setPosition] = useState(at);
  const opener = useRef<HTMLElement | null>(
    document.activeElement instanceof HTMLElement ? document.activeElement : null,
  );

  // Keep the menu inside the window.
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    const { width, height } = el.getBoundingClientRect();
    setPosition({
      x: Math.max(EDGE, Math.min(at.x, window.innerWidth - width - EDGE)),
      y: Math.max(EDGE, Math.min(at.y, window.innerHeight - height - EDGE)),
    });
  }, [at]);

  useEffect(() => {
    root.current?.querySelector<HTMLElement>(`[data-index="${String(active)}"]`)?.focus();
  }, [active]);

  useEffect(() => {
    const outside = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) onClose();
    };
    const away = () => {
      onClose();
    };
    window.addEventListener("pointerdown", outside, true);
    window.addEventListener("resize", away);
    window.addEventListener("wheel", away, { passive: true });
    return () => {
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("resize", away);
      window.removeEventListener("wheel", away);
    };
  }, [onClose]);

  const close = () => {
    onClose();
    if (opener.current?.isConnected) opener.current.focus();
  };

  const choose = (item: MenuItem) => {
    if (item.disabled) return;
    close();
    item.onSelect();
  };

  const numbered = entries.map((entry, i) => ({ entry, i, n: entries.slice(0, i + 1).filter((e) => e !== "separator").length - 1 }));
  return (
    <div
      ref={root}
      role="menu"
      aria-label={label}
      tabIndex={-1}
      style={{ left: position.x, top: position.y }}
      onContextMenu={(event) => {
        event.preventDefault();
      }}
      onKeyDown={(event) => {
        const move = (to: number) => {
          event.preventDefault();
          setActive((to + items.length) % items.length);
        };
        if (event.key === "ArrowDown") move(active + 1);
        else if (event.key === "ArrowUp") move(active - 1);
        else if (event.key === "Home") move(0);
        else if (event.key === "End") move(items.length - 1);
        else if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          close();
        } else if (event.key === "Tab") {
          event.preventDefault();
          close();
        } else if (event.key.length === 1 && /\S/.test(event.key)) {
          const letter = event.key.toLowerCase();
          const order = [...items.slice(active + 1), ...items.slice(0, active + 1)];
          const hit = order.find((i) => i.label.toLowerCase().startsWith(letter));
          if (hit) move(items.indexOf(hit));
        }
      }}
      className="pop-in fixed z-[60] min-w-[13rem] max-w-[18rem] rounded-lg border border-line-strong bg-elev p-1 shadow-[0_24px_48px_-20px_rgb(0_0_0/0.9)] focus:outline-none"
    >
      {numbered.map(({ entry, i, n }) => {
        if (entry === "separator") {
          return <div key={`sep-${String(i)}`} role="separator" className="my-1 h-px bg-line" />;
        }
        return (
          <button
            key={entry.id}
            type="button"
            role="menuitem"
            data-index={n}
            tabIndex={n === active ? 0 : -1}
            aria-disabled={entry.disabled ? true : undefined}
            aria-keyshortcuts={entry.shortcut === "Del" ? "Delete" : entry.shortcut}
            aria-describedby={entry.disabled && note ? noteId : undefined}
            onMouseEnter={() => {
              setActive(n);
            }}
            onClick={() => {
              choose(entry);
            }}
            className={`flex w-full items-center gap-3 rounded-md px-2.5 py-1.5 text-left text-sm focus:bg-raised focus:shadow-[inset_2px_0_0_var(--ember)] focus:outline-none aria-disabled:cursor-not-allowed aria-disabled:text-faint ${entry.danger ? "text-down" : "text-fg"}`}
          >
            <span className="flex-1 truncate">{entry.label}</span>
            {entry.shortcut ? <kbd aria-hidden className="font-mono text-[11px] text-faint">{entry.shortcut}</kbd> : null}
          </button>
        );
      })}
      {note ? (
        <p id={noteId} role="none" className="mt-1 border-t border-line px-2.5 pb-1 pt-2 text-xs text-muted">
          {note}
        </p>
      ) : null}
    </div>
  );
}
