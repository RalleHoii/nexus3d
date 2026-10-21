import { useEffect, useRef } from "react";

import { isTyping } from "../ui/keys";

export type ShortcutKey = "n" | "e" | "i" | "delete" | "/" | "?" | "mod+k" | "mod+z";

export const SHORTCUTS: { keys: string; does: string }[] = [
  { keys: "N", does: "Add a website, device, Docker host or configuration" },
  { keys: "E", does: "Edit the selected resource" },
  { keys: "Del", does: "Delete the selected resource (with Undo)" },
  { keys: "I", does: "Investigate the selected resource" },
  { keys: "/", does: "Search the inventory" },
  { keys: "MOD K", does: "Command palette: resources, actions, settings" },
  { keys: "MOD Z", does: "Undo the last deletion" },
  { keys: "Right click, ⋯", does: "Actions of a resource or a zone" },
  { keys: "?", does: "This overview" },
  { keys: "Esc", does: "Close a panel, menu or dialog" },
];

function keyOf(event: KeyboardEvent): ShortcutKey | null {
  const mod = event.metaKey || event.ctrlKey;
  const key = event.key.toLowerCase();
  if (mod && !event.altKey && !event.shiftKey && (key === "k" || key === "z")) return `mod+${key}`;
  if (mod || event.altKey) return null;
  if (event.key === "Delete" || event.key === "Backspace") return "delete";
  if (event.key === "?" || event.key === "/") return event.key;
  if (!event.shiftKey && (key === "n" || key === "e" || key === "i")) return key;
  return null;
}

/**
 * Global keys of the console. They do nothing while typing in a field and, except
 * the command palette, while a dialog is open; dialogs and menus handle their own.
 */
export function useShortcuts(handlers: Partial<Record<ShortcutKey, () => boolean | undefined>>): void {
  const latest = useRef(handlers);
  useEffect(() => {
    latest.current = handlers;
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      const key = keyOf(event);
      if (!key) return;
      if (isTyping(event.target)) return;
      const modal = document.querySelector('[aria-modal="true"], [role="menu"]');
      if (modal && key !== "mod+k") return;
      const handler = latest.current[key];
      // A handler returns false when it did nothing, e.g. no selection: keep the default.
      if (handler && handler() !== false) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, []);
}
