import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { AccountDialog } from "../account/AccountDialog";
import { api } from "../api/client";
import { useSources } from "../api/queries";
import { ROLE_LABEL, useCan, useSession } from "../auth/session";
import { MOD } from "../ui/keys";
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
    <ul className="flex min-w-0 items-center gap-4 overflow-hidden" aria-label="Sources">
      {data.map((source) => (
        <li
          key={source.id}
          title={
            source.last_sync_error
              ? `${source.name}: sync failed`
              : source.last_sync_at
                ? `${source.name}: synced ${timeAgo(source.last_sync_at)}`
                : `${source.name}: never synced`
          }
          className="mono-label flex items-center gap-2 whitespace-nowrap text-muted"
        >
          <span
            aria-hidden
            className={`h-1.5 w-1.5 rounded-full ${source.last_sync_error ? "bg-down" : "bg-healthy"}`}
          />
          <span className="text-fg normal-case">{source.name}</span>
          {source.last_sync_error ? (
            <span className="text-down">sync failed: {source.last_sync_error}</span>
          ) : source.last_sync_at ? (
            <span className="hidden 2xl:inline">synced {timeAgo(source.last_sync_at)}</span>
          ) : (
            <span className="hidden 2xl:inline">never synced</span>
          )}
        </li>
      ))}
    </ul>
  );
}

function UserMenu({ onSettings }: { onSettings: (() => void) | null }) {
  const client = useQueryClient();
  const session = useSession().data;
  const [account, setAccount] = useState(false);
  return (
    <div className="flex items-center gap-2 border-l border-line pl-4">
      {onSettings ? (
        <button
          type="button"
          onClick={onSettings}
          className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
        >
          Settings
        </button>
      ) : null}
      <button
        type="button"
        onClick={() => {
          setAccount(true);
        }}
        title={session?.role ? `${ROLE_LABEL[session.role]}: account, password, two-factor` : undefined}
        className="mono-label flex items-center gap-1.5 rounded-md px-2 py-1 normal-case text-muted hover:bg-elev hover:text-fg"
      >
        {session?.username}
        {session?.role && session.role !== "admin" ? (
          <span className="rounded border border-line px-1 text-[0.6rem] uppercase text-faint">{session.role}</span>
        ) : null}
      </button>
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
        className="mono-label whitespace-nowrap rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
      >
        Sign out
      </button>
      {account ? (
        <AccountDialog
          onClose={() => {
            setAccount(false);
          }}
        />
      ) : null}
    </div>
  );
}

export type View = "3d" | "list" | "audit";

const VIEW_LABEL: Record<View, string> = { "3d": "Topology", list: "List", audit: "Audit" };

export function Header({ view, onView, canRender3d, onAdd, onPalette, onSettings }: {
  view: View;
  onView: (view: View) => void;
  canRender3d: boolean;
  onAdd: () => void;
  onPalette: () => void;
  /** null: the role has no settings to change. */
  onSettings: (() => void) | null;
}) {
  const can = useCan();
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
      {can.change ? (
        <button
          type="button"
          onClick={onAdd}
          aria-keyshortcuts="N"
          className="flex items-center gap-1.5 rounded-md bg-ember px-2.5 py-1 text-sm font-medium text-bg hover:brightness-110"
        >
          <span aria-hidden>+</span> Add
        </button>
      ) : null}
      <button
        type="button"
        onClick={onPalette}
        aria-keyshortcuts="Control+K Meta+K"
        className="flex w-56 items-center gap-2 rounded-md border border-line px-2.5 py-1 text-left text-sm text-faint hover:border-line-strong hover:text-muted"
      >
        <span className="flex-1">Search or run…</span>
        <kbd className="font-mono text-[11px]">{MOD}K</kbd>
      </button>
      <SimulationMenu />
      <div className="ml-auto flex items-center gap-4">
        <SourcesStatus />
        <UserMenu onSettings={onSettings} />
      </div>
    </header>
  );
}
