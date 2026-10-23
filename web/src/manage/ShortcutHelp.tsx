import { useAiHidden } from "../api/queries";
import { Dialog } from "../ui/Dialog";
import { MOD } from "../ui/keys";
import { SHORTCUTS } from "./shortcuts";

export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  const aiHidden = useAiHidden();
  return (
    <Dialog label="Keyboard shortcuts" onClose={onClose} className="max-w-md">
      <div className="flex items-center justify-between border-b border-line px-5 py-4">
        <h2 className="text-lg font-medium tracking-[-0.01em]">Keyboard shortcuts</h2>
        <button type="button" data-autofocus onClick={onClose} aria-label="Close" className="rounded p-1 text-muted hover:bg-elev hover:text-fg">
          ✕
        </button>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2.5 overflow-y-auto px-5 py-4 text-sm">
        {SHORTCUTS.filter((s) => !(s.ai && aiHidden)).map((s) => (
          <div key={s.keys} className="contents">
            <dt>
              <kbd className="rounded border border-line bg-bg px-1.5 py-0.5 font-mono text-xs text-fg">
                {s.keys.replace("MOD ", MOD)}
              </kbd>
            </dt>
            <dd className="text-muted">{s.does}</dd>
          </div>
        ))}
      </dl>
    </Dialog>
  );
}
