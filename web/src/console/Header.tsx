import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { useSources } from "../api/queries";
import { ROLE_LABEL, useCan, useSession } from "../auth/session";
import { MOD } from "../ui/keys";
import { AlertBell } from "../alerts/AlertBell";
import { unsubscribePush } from "../alerts/push";
import { UpdateNote } from "../settings/Updates";
import { SimulationMenu } from "./Simulation";
import { timeAgo } from "../ui/time";
import { syncHint } from "../ui/syncError";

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
              ? `${source.name}: ${syncHint(source.last_sync_error)}`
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
            <span className="text-down">sync failed: {source.last_sync_error.replace("_", " ")}</span>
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

function UserMenu({ onSettings, onAccount }: { onSettings: (() => void) | null; onAccount: () => void }) {
  const client = useQueryClient();
  const session = useSession().data;
  const account = useQuery({ queryKey: ["account"], queryFn: ({ signal }) => api.account(signal) }).data;
  const noSecondFactor = account !== undefined && !account.second_factor;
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
        onClick={onAccount}
        aria-label={`Account of ${session?.username ?? ""}: two-factor sign-in, password, sessions`}
        title={session?.role ? `${ROLE_LABEL[session.role]}: two-factor sign-in, password, sessions` : undefined}
        className="mono-label flex items-center gap-1.5 rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
      >
        <svg aria-hidden viewBox="0 0 16 16" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="1.5">
          <circle cx="8" cy="5.5" r="2.75" />
          <path d="M2.75 14c.6-2.9 2.7-4.25 5.25-4.25S12.65 11.1 13.25 14" />
        </svg>
        <span className="normal-case">{session?.username}</span>
        {session?.role && session.role !== "admin" ? (
          <span className="rounded border border-line px-1 text-[0.6rem] uppercase text-faint">{session.role}</span>
        ) : null}
        {noSecondFactor ? (
          <span className="rounded bg-ember/15 px-1 text-[0.6rem] text-ember">2FA off</span>
        ) : null}
      </button>
      <button
        type="button"
        onClick={() => {
          // This browser's push subscription ends with the sign-in (ADR 0034).
          void unsubscribePush()
            .catch(() => undefined)
            .then(() => api.logout())
            .catch(() => null)
            .then(() => {
              // Drop all data of the session, then show the sign-in screen.
              client.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
              client.setQueryData(["session"], { authenticated: false, setup_required: false });
            });
        }}
        title={session?.via_portal ? "Ends this session; your sign-in portal signs you in again on the next visit." : undefined}
        className="mono-label whitespace-nowrap rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
      >
        Sign out
      </button>
    </div>
  );
}

export type View = "city" | "3d" | "list" | "audit";

const VIEW_LABEL: Record<View, string> = { city: "City", "3d": "Topology", list: "List", audit: "Audit" };

export function Header({ view, onView, canRender3d, onAdd, onPalette, onSettings, onAccount, onAlertSettings, assistant = null }: {
  view: View;
  onView: (view: View) => void;
  canRender3d: boolean;
  onAdd: () => void;
  onPalette: () => void;
  /** null: the role has no settings to change. */
  onSettings: (() => void) | null;
  onAccount: () => void;
  /** Settings → Alerts, for administrators. */
  onAlertSettings: (() => void) | null;
  /** The assistant panel; null while AI is switched off (ADR 0026). */
  assistant?: { open: boolean; toggle: () => void } | null;
}) {
  const can = useCan();
  return (
    // A phone wraps the header into rows (scrolling it would cut off its menus).
    <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-4 py-2 md:h-12 md:flex-nowrap md:gap-6 md:py-0">
      <Wordmark />
      <div role="group" aria-label="View" className="flex rounded-md border border-line p-0.5">
        {(["city", "3d", "list", "audit"] as const).map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={view === v}
            disabled={(v === "3d" || v === "city") && !canRender3d}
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
        className="flex items-center gap-2 rounded-md border border-line px-2.5 py-1 text-left text-sm text-faint hover:border-line-strong hover:text-muted md:w-56"
      >
        <span className="flex-1">Search<span className="hidden md:inline"> or run…</span></span>
        <kbd className="hidden font-mono text-[11px] md:inline">{MOD}K</kbd>
      </button>
      <SimulationMenu />
      <AlertBell onSettings={onAlertSettings} />
      <div className="ml-auto flex items-center gap-4">
        {can.admin ? <UpdateNote /> : null}
        <div className="hidden min-w-0 md:block">
          <SourcesStatus />
        </div>
        {assistant ? (
          <button
            type="button"
            onClick={assistant.toggle}
            aria-pressed={assistant.open}
            aria-keyshortcuts="A"
            title="Assistant (A)"
            className="mono-label flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1 text-muted hover:border-line-strong hover:text-fg aria-pressed:border-ember/60 aria-pressed:text-fg"
          >
            <span aria-hidden className="inline-block h-1.5 w-1.5 rounded-full bg-ember" />
            Assistant
          </button>
        ) : null}
        <UserMenu onSettings={onSettings} onAccount={onAccount} />
      </div>
    </header>
  );
}
