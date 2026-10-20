import type { Resource } from "../api/client";
import { SHARED_ZONE } from "../topology/layout";
import { TYPE_LABEL } from "../topology/vocabulary";
import { StatusIcon } from "../ui/StatusIcon";

export function ResourceList({ resources, selectedId, onSelect, wide = false }: {
  resources: readonly Resource[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  wide?: boolean;
}) {
  if (resources.length === 0) {
    return <p className="p-4 text-sm text-muted">No resources match the filters.</p>;
  }
  return (
    <ul aria-label="Resources" className="divide-y divide-line">
      {resources.map((r) => (
        <li key={r.id}>
          <button
            type="button"
            aria-current={r.id === selectedId}
            data-resource-id={r.id}
            onClick={() => {
              onSelect(r.id);
            }}
            className="grid w-full grid-cols-[auto_1fr_auto] items-center gap-3 px-4 py-2 text-left hover:bg-elev aria-[current=true]:bg-elev aria-[current=true]:shadow-[inset_2px_0_0_var(--ember)]"
          >
            <StatusIcon status={r.status} />
            <span className="min-w-0">
              <span className="block truncate text-sm">{r.name}</span>
              <span className="mono-label block truncate text-faint">
                {TYPE_LABEL[r.type]}
                {wide && <> · {r.zone ?? SHARED_ZONE}</>}
              </span>
            </span>
            {r.stale && <span className="mono-label text-unknown">stale</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}
