import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import { useSources } from "../api/queries";
import { SettingsDialog } from "../settings/SettingsDialog";
import { SimulationMenu } from "./Simulation";
import { timeAgo } from "../ui/time";

function Wordmark() {
  return (
    <span className="inline-flex items-baseline gap-0.5 text-lg font-medium tracking-[-0.01em]">
      Nexus3d
      <span aria-hidden className="caret inline-block h-[0.18em] w-[0.55em] rounded-[1px] bg-ember" />
    </span>
  );
}

function SourcesStatus() {
  const { data, isError } = useSources();
  if (isError) {
    return (
      <span className="mono-label flex items-center gap-2 text-down">
        <span aria-hidden className="h-1.5 w-1.5 rounded-[1px] bg-down" />
        Backend unreachable
      </span>
    );
  }
  if (!data) return <span className="mono-label text-faint">Connecting…</span>;
  return (
    <ul className="flex items-center gap-4" aria-label="Sources">
      {data.map((source) => (
        <li key={source.id} className="mono-label flex items-center gap-2 text-muted">
          <span
            aria-hidden
            className={`h-1.5 w-1.5 rounded-full ${source.last_sync_error ? "bg-down" : "bg-healthy"}`}
          />
          <span className="text-fg normal-case">{source.name}</span>
          {source.last_sync_error ? (
            <span className="text-down">sync failed: {source.last_sync_error}</span>
          ) : source.last_sync_at ? (
            <span>synced {timeAgo(source.last_sync_at)}</span>
          ) : (
            <span>never synced</span>
          )}
        </li>
      ))}
    </ul>
  );
}

function UserMenu() {
  const client = useQueryClient();
  const session = client.getQueryData<{ username?: string | null }>(["session"]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  return (
    <div className="flex items-center gap-2 border-l border-line pl-4">
      <button
        type="button"
        onClick={() => {
          setSettingsOpen(true);
        }}
        className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
      >
        Settings
      </button>
      {settingsOpen ? (
        <SettingsDialog
          onClose={() => {
            setSettingsOpen(false);
          }}
        />
      ) : null}
      <span className="mono-label normal-case text-muted">{session?.username}</span>
      <button
        type="button"
        onClick={() => {
          void api
            .logout()
            .catch(() => null)
            .then(() => {
              // Drop all data of the session, then show the sign-in screen.
              client.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
              client.setQueryData(["session"], { authenticated: false, setup_required: false });
            });
        }}
        className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
      >
        Sign out
      </button>
    </div>
  );
}

export type View = "3d" | "list" | "audit";

const VIEW_LABEL: Record<View, string> = { "3d": "Topology", list: "List", audit: "Audit" };

export function Header({ view, onView, canRender3d }: {
  view: View;
  onView: (view: View) => void;
  canRender3d: boolean;
}) {
  return (
    <header className="flex h-12 shrink-0 items-center gap-6 border-b border-line px-4">
      <Wordmark />
      <div role="group" aria-label="View" className="flex rounded-md border border-line p-0.5">
        {(["3d", "list", "audit"] as const).map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={view === v}
            disabled={v === "3d" && !canRender3d}
            onClick={() => {
              onView(v);
            }}
            className="mono-label rounded px-2.5 py-1 text-muted aria-pressed:bg-elev aria-pressed:text-fg disabled:opacity-40"
          >
            {VIEW_LABEL[v]}
          </button>
        ))}
      </div>
      <SimulationMenu />
      <div className="ml-auto flex items-center gap-4">
        <SourcesStatus />
        <UserMenu />
      </div>
    </header>
  );
}
