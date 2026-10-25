import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { localTime } from "../ui/time";
import { errorText } from "./save";

const RELEASES = "https://github.com/RalleHoii/nexus3d/releases/";

/** Whether a newer release exists (ADR 0032): opt-in, for administrators. */
export function UpdatesSection() {
  const client = useQueryClient();
  const status = useQuery({ queryKey: ["updates"], queryFn: ({ signal }) => api.updates(signal) });
  const change = useMutation({
    mutationFn: (enabled: boolean) => api.setUpdates(enabled),
    onSuccess: (next) => {
      client.setQueryData(["updates"], next);
    },
  });
  const data = status.data;
  if (!data) return null;
  return (
    <section aria-label="Updates" className="mt-6 border-t border-line pt-4">
      <h3 className="mono-label text-faint">Updates</h3>
      <label className="mt-2 flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={data.enabled}
          disabled={data.pinned || change.isPending}
          onChange={(e) => {
            change.mutate(e.target.checked);
          }}
          className="mt-1 accent-[var(--ember)]"
        />
        <span>
          Tell administrators when a newer version is out
          <span className="block text-xs text-faint">
            Once a day Nexus3d asks GitHub for the latest release. Nothing about this installation is sent.
            {data.pinned ? " Set by the operator (NEXUS3D_UPDATE_CHECK)." : ""}
          </span>
        </span>
      </label>
      <p className="mt-2 text-sm text-muted">
        This is version {data.current}.
        {data.newer && data.latest ? ` Version ${data.latest} is out.` : ""}
        {data.checked_at ? ` Last asked ${localTime(data.checked_at)}${data.failed ? " (no answer)" : ""}.` : ""}
      </p>
      {change.error ? <p role="alert" className="mt-1 text-sm text-down">{errorText(change.error)}</p> : null}
    </section>
  );
}

/** A note in the header for administrators while a newer release exists. */
export function UpdateNote() {
  const status = useQuery({
    queryKey: ["updates"],
    queryFn: ({ signal }) => api.updates(signal),
    refetchInterval: 3_600_000,
  });
  const data = status.data;
  // The server takes only this repository's release pages; checked here again.
  if (!data?.enabled || !data.newer || !data.latest || !data.url?.startsWith(RELEASES)) return null;
  return (
    <a
      href={data.url}
      target="_blank"
      rel="noopener noreferrer"
      className="mono-label rounded-md border border-ember/60 px-2 py-1 text-fg hover:border-ember"
    >
      {data.latest} is out
    </a>
  );
}
