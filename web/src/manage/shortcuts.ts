import { useEffect, useRef } from "react";

import { IS_MAC, isTyping } from "../ui/keys";

export type ShortcutKey = "n" | "e" | "i" | "c" | "a" | "delete" | "/" | "?" | "mod+k" | "mod+z";

/** `ai`: shown only while AI is in use (ADR 0026). */
export const SHORTCUTS: { keys: string; does: string; ai?: boolean }[] = [
  { keys: "N", does: "Add a website, device, Docker host or configuration" },
  { keys: "E", does: "Edit the focused or selected resource" },
  { keys: IS_MAC ? "⌫ or Del" : "Del", does: "Delete the focused or selected resource (with Undo)" },
  { keys: "I", does: "Investigate the focused or selected resource" },
  { keys: "C", does: "Connect the focused or selected resource: then pick the other one" },
  { keys: "A", does: "Open or close the assistant", ai: true },
  { keys: "/", does: "Search the inventory" },
  { keys: "MOD K", does: "Command palette: resources, actions, settings" },
  { keys: "MOD Z", does: "Undo the last deletion or copy" },
  { keys: "Right click, ⋯", does: "Actions of a resource or a zone" },
  { keys: "?", does: "This overview" },
  { keys: "Esc", does: "Close a panel, menu or dialog" },
];

function keyOf(event: KeyboardEvent): ShortcutKey | null {
  const mod = event.metaKey || event.ctrlKey;
  const key = event.key.toLowerCase();
  if (mod && !event.altKey && !event.shiftKey && (key === "k" || key === "z")) return `mod+${key}`;
  if (mod || event.altKey) return null;
  // ⌫ is the delete key of Mac keyboards; elsewhere Backspace only edits text.
  if (event.key === "Delete" || (IS_MAC && event.key === "Backspace")) return "delete";
  if (event.key === "?" || event.key === "/") return event.key;
  if (!event.shiftKey && (key === "n" || key === "e" || key === "i" || key === "c" || key === "a")) return key;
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
      // The palette also opens from a text field (Ctrl/Cmd+K edits nothing there).
      if (isTyping(event.target) && key !== "mod+k") return;
      // Dialogs and menus handle their own keys; from a menu, Ctrl/Cmd+K moves on.
      if (document.querySelector('[aria-modal="true"]')) return;
      if (document.querySelector('[role="menu"]') && key !== "mod+k") return;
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
