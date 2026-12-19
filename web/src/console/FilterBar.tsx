import type { ResourceType, Status } from "../api/client";
import { type Filters, toggle } from "../topology/filters";
import { RESOURCE_TYPES, STATUS_LABEL, STATUSES, TYPE_LABEL } from "../topology/vocabulary";
import { StatusIcon } from "../ui/StatusIcon";

function Chip({ pressed, onClick, children }: {
  pressed: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className="flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-muted hover:border-line-strong aria-pressed:border-ember aria-pressed:text-fg"
    >
      {children}
    </button>
  );
}

export function FilterBar({ filters, onChange, presentTypes, counts }: {
  filters: Filters;
  onChange: (filters: Filters) => void;
  presentTypes: ReadonlySet<ResourceType>;
  counts: Record<Status, number>;
}) {
  return (
    <div className="space-y-3 border-b border-line p-4">
      <input
        type="search"
        value={filters.query}
        onChange={(e) => {
          onChange({ ...filters, query: e.target.value });
        }}
        placeholder="Search name, id or zone"
        aria-label="Search resources"
        className="w-full rounded-md border border-line-control bg-bg px-3 py-1.5 text-sm placeholder:text-faint focus:border-ember focus:outline-none focus:ring-1 focus:ring-ember"
      />
      <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1.5">
        {STATUSES.map((status) => (
          <Chip
            key={status}
            pressed={filters.statuses.has(status)}
            onClick={() => {
              onChange({ ...filters, statuses: toggle(filters.statuses, status) });
            }}
          >
            <StatusIcon status={status} />
            {STATUS_LABEL[status]}
            <span className="font-mono text-faint tabular-nums">{counts[status]}</span>
          </Chip>
        ))}
      </div>
      <div role="group" aria-label="Filter by type" className="flex flex-wrap gap-1.5">
        {RESOURCE_TYPES.filter((t) => presentTypes.has(t)).map((type: ResourceType) => (
          <Chip
            key={type}
            pressed={filters.types.has(type)}
            onClick={() => {
              onChange({ ...filters, types: toggle(filters.types, type) });
            }}
          >
            {TYPE_LABEL[type]}
          </Chip>
        ))}
      </div>
    </div>
  );
}
