import type { Resource } from "../api/client";
import { SHARED_ZONE } from "../topology/layout";
import { TYPE_LABEL } from "../topology/vocabulary";
import { menuPoint } from "../ui/point";
import { StatusIcon } from "../ui/StatusIcon";
import { failingFor } from "./historyText";
import { useNow } from "../ui/useNow";
import { useNames } from "../topology/names";

export function ResourceList({ resources, selectedId, onSelect, onMenu, wide = false, empty }: {
  resources: readonly Resource[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Right click, the context menu key or the "⋯" button. */
  onMenu?: (id: string, at: { x: number; y: number }) => void;
  wide?: boolean;
  /** Shown when nothing matches, e.g. how to add the first resource. */
  empty?: React.ReactNode;
}) {
  const now = useNow();
  const names = useNames();
  if (resources.length === 0) {
    return <div className="p-4 text-sm text-muted">{empty ?? "No resources match the filters."}</div>;
  }
  return (
    <ul aria-label="Resources" className="divide-y divide-line">
      {resources.map((r) => (
        <li key={r.id} className="group relative">
          <button
            type="button"
            aria-current={r.id === selectedId}
            data-resource-id={r.id}
            onClick={() => {
              onSelect(r.id);
            }}
            onContextMenu={(event) => {
              if (!onMenu) return;
              event.preventDefault();
              onMenu(r.id, menuPoint(event));
            }}
            className="grid w-full grid-cols-[auto_1fr_auto] items-center gap-3 py-2 pl-4 pr-10 text-left hover:bg-elev aria-[current=true]:bg-elev aria-[current=true]:shadow-[inset_2px_0_0_var(--ember)]"
          >
            <StatusIcon status={r.status} />
            <span className="min-w-0">
              <span className="block truncate text-sm">{names.shown(r)}</span>{" "}
              <span className="mono-label block truncate text-faint">
                {TYPE_LABEL[r.type]}
                {wide && <> · {r.zone ?? SHARED_ZONE}</>}
              </span>
            </span>
            {r.stale && <span className="mono-label text-unknown">stale</span>}
            {failingFor(r.status, r.failing_since, now) ? (
              <span className={`mono-label ${r.status === "down" ? "text-down" : "text-degraded"}`}>
                {failingFor(r.status, r.failing_since, now)}
              </span>
            ) : null}
            {r.flapping && (
              <span className="mono-label text-degraded" title="Its status changed more than four times in the last 30 minutes.">
                flapping
              </span>
            )}
          </button>
          {onMenu ? (
            <button
              type="button"
              aria-label={`Actions for ${r.name}`}
              aria-haspopup="menu"
              onClick={(event) => {
                const rect = event.currentTarget.getBoundingClientRect();
                onMenu(r.id, { x: rect.right - 8, y: rect.bottom + 4 });
              }}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-muted opacity-0 hover:bg-raised hover:text-fg focus:opacity-100 group-hover:opacity-100 group-has-[[aria-current=true]]:opacity-100"
            >
              ⋯
            </button>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
