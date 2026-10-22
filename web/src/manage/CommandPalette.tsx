import { useId, useMemo, useState } from "react";

import { Dialog } from "../ui/Dialog";
import { score } from "./score";

export type CommandGroup = "Selected" | "Connect" | "Actions" | "Resources" | "Zones" | "Views" | "Account" | "Settings";

export interface Command {
  id: string;
  group: CommandGroup;
  label: string;
  /** Right-aligned detail, e.g. type and zone, or a shortcut. */
  hint?: string;
  keywords?: string;
  /** Why it cannot be done: shown greyed out with this reason, never run. */
  disabled?: string;
  run: () => void;
}

const ORDER: CommandGroup[] = ["Selected", "Connect", "Actions", "Resources", "Zones", "Views", "Account", "Settings"];
const LIMIT = 60;
const RESOURCES_WITHOUT_QUERY = 6;

/** Ctrl/Cmd+K: resources, actions and settings in one search. */
export function CommandPalette({ commands, onClose }: { commands: Command[]; onClose: () => void }) {
  const id = useId();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);

  const shown = useMemo(() => {
    const scored: { c: Command; s: number }[] = [];
    for (const c of commands) {
      const byLabel = score(c.label, query);
      // A match in the label beats one only in the keywords.
      const s = byLabel ?? (c.keywords ? score(c.keywords, query) : null);
      if (s !== null) scored.push({ c, s: byLabel === null ? s - 40 : s });
    }
    const groups = ORDER.map((group) => {
      const items = scored.filter((x) => x.c.group === group).sort((a, b) => b.s - a.s);
      // Long groups wait for a query: one entry per resource or per pair to connect.
      const capped = query.trim()
        ? items
        : group === "Connect"
          ? []
          : group === "Resources" || group === "Zones"
            ? items.slice(0, RESOURCES_WITHOUT_QUERY)
            : items;
      return { group, items: capped, best: capped[0]?.s ?? -Infinity };
    });
    // Without a query in the fixed order; with one, the group with the best match first.
    if (query.trim()) groups.sort((a, b) => b.best - a.best || ORDER.indexOf(a.group) - ORDER.indexOf(b.group));
    return groups.flatMap((g) => g.items.map((x) => x.c)).slice(0, LIMIT);
  }, [commands, query]);

  const current = Math.min(active, Math.max(0, shown.length - 1));
  const run = (command: Command | undefined) => {
    if (!command || command.disabled) return;
    onClose();
    command.run();
  };

  return (
    <Dialog label="Command palette" onClose={onClose} align="top" className="max-w-xl">
      <input
        role="combobox"
        aria-label="Search resources and actions"
        aria-expanded="true"
        aria-controls={`${id}-list`}
        aria-activedescendant={shown[current] ? `${id}-${shown[current].id}` : undefined}
        aria-autocomplete="list"
        data-autofocus
        value={query}
        placeholder="Search resources, actions and settings…"
        onChange={(e) => {
          setQuery(e.target.value);
          setActive(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const step = e.key === "ArrowDown" ? 1 : -1;
            setActive((current + step + shown.length) % Math.max(1, shown.length));
          } else if (e.key === "Enter") {
            e.preventDefault();
            run(shown[current]);
          }
        }}
        className="w-full border-b border-line bg-transparent px-5 py-4 text-base placeholder:text-faint focus:outline-none"
      />
      <div id={`${id}-list`} role="listbox" aria-label="Results" className="max-h-[50svh] overflow-y-auto p-2">
        {/* Groups in the order of the results, so the arrow keys follow what is seen. */}
        {[...new Set(shown.map((c) => c.group))].map((group) => {
          const items = shown.map((command, i) => ({ command, i })).filter((x) => x.command.group === group);
          return (
            <div key={group} role="group" aria-labelledby={`${id}-group-${group}`}>
              <p id={`${id}-group-${group}`} role="presentation" className="mono-label px-3 pb-1 pt-3 text-faint">
                {group}
              </p>
              {items.map(({ command, i }) => (
                <div
                  key={command.id}
                  id={`${id}-${command.id}`}
                  role="option"
                  aria-selected={i === current}
                  aria-disabled={command.disabled ? true : undefined}
                  onMouseMove={() => {
                    if (i !== current) setActive(i);
                  }}
                  onClick={() => {
                    run(command);
                  }}
                  className="flex cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-sm aria-disabled:cursor-not-allowed aria-disabled:text-faint aria-selected:bg-elev"
                >
                  <span className="min-w-0 flex-1 truncate">{command.label}</span>
                  {command.disabled || command.hint ? (
                    <span className="mono-label max-w-[55%] shrink-0 truncate normal-case text-faint" title={command.disabled}>
                      {command.disabled ?? command.hint}
                    </span>
                  ) : null}
                </div>
              ))}
            </div>
          );
        })}
        {shown.length === 0 ? (
          <p className="px-3 py-6 text-center text-sm text-faint">Nothing found for “{query}”.</p>
        ) : null}
      </div>
      <p aria-live="polite" className="sr-only">
        {query.trim() ? `${String(shown.length)} results` : ""}
      </p>
      <p className="mono-label flex gap-4 border-t border-line px-5 py-2.5 text-faint">
        <span>↑↓ move</span>
        <span>↵ run</span>
        <span>esc close</span>
      </p>
    </Dialog>
  );
}
