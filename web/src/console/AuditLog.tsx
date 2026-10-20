import { useInfiniteQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import { localTime } from "../ui/time";

const OUTCOME: Record<string, string> = {
  success: "text-healthy",
  denied: "text-degraded",
  failed: "text-down",
};

/** Read-only view of the append-only audit log. */
export function AuditLog() {
  const query = useInfiniteQuery({
    queryKey: ["audit"],
    queryFn: ({ pageParam, signal }) => api.audit(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const entries = query.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <section aria-label="Audit log" className="min-h-0 flex-1 overflow-y-auto p-6">
      <h1 className="text-xl font-medium tracking-[-0.02em]">Audit log</h1>
      <p className="mt-1 text-sm text-muted">
        Every sign-in, simulation change, investigation and tool call, newest first. Entries
        cannot be changed or deleted through Nexus3d.
      </p>
      <table className="mt-6 w-full text-left text-sm">
        <thead className="mono-label text-faint">
          <tr className="border-b border-line">
            <th className="py-2 pr-4 font-normal">Time</th>
            <th className="py-2 pr-4 font-normal">Actor</th>
            <th className="py-2 pr-4 font-normal">Action</th>
            <th className="py-2 pr-4 font-normal">Outcome</th>
            <th className="py-2 font-normal">Detail</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {entries.map((e) => (
            <tr key={e.id}>
              <td className="whitespace-nowrap py-1.5 pr-4 font-mono text-xs text-faint">
                {localTime(e.at)}
              </td>
              <td className="py-1.5 pr-4">{e.actor}</td>
              <td className="py-1.5 pr-4 font-mono text-xs">{e.action}</td>
              <td className={`py-1.5 pr-4 font-mono text-xs ${OUTCOME[e.outcome] ?? ""}`}>
                {e.outcome}
              </td>
              <td className="py-1.5 text-muted">{e.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {query.hasNextPage && (
        <button
          type="button"
          disabled={query.isFetchingNextPage}
          onClick={() => {
            void query.fetchNextPage();
          }}
          className="mono-label mt-4 rounded-md border border-line px-3 py-1.5 text-muted hover:text-fg"
        >
          Load older entries
        </button>
      )}
    </section>
  );
}
