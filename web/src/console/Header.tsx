import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";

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

function SourcesStatus({ stacked = false }: { stacked?: boolean }) {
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
    <ul
      className={stacked ? "flex flex-col items-start gap-1.5" : "flex min-w-0 items-center gap-4 overflow-hidden"}
      aria-label="Sources"
    >
      {data.map((source) => (
        <li
          key={source.id}
          title={
            source.last_sync_error
              ? `${source.name}: ${source.last_sync_detail ? `${source.last_sync_detail}; ` : ""}${syncHint(source.last_sync_error)}`
              : source.last_sync_at
                ? `${source.name}: synced ${timeAgo(source.last_sync_at)}`
                : `${source.name}: never synced`
          }
          className={`mono-label flex items-center gap-2 text-muted ${stacked ? "flex-wrap" : "whitespace-nowrap"}`}
        >
          <span
            aria-hidden
            className={`h-1.5 w-1.5 rounded-full ${source.last_sync_error ? "bg-down" : "bg-healthy"}`}
          />
          <span className="text-fg normal-case">{source.name}</span>
          {source.last_sync_error ? (
            <span className="text-down">sync failed: {source.last_sync_error.replace("_", " ")}</span>
          ) : source.last_sync_at ? (
            <span className={stacked ? "" : "hidden 2xl:inline"}>synced {timeAgo(source.last_sync_at)}</span>
          ) : (
            <span className={stacked ? "" : "hidden 2xl:inline"}>never synced</span>
          )}
        </li>
      ))}
    </ul>
  );
}

function UserMenu({
  onSettings,
  onAccount,
  stacked = false,
}: {
  onSettings: (() => void) | null;
  onAccount: () => void;
  stacked?: boolean;
}) {
  const client = useQueryClient();
  const session = useSession().data;
  const account = useQuery({ queryKey: ["account"], queryFn: ({ signal }) => api.account(signal) }).data;
  const noSecondFactor = account !== undefined && !account.second_factor;
  return (
    <div className={stacked ? "flex flex-col items-stretch gap-2" : "flex items-center gap-2 border-l border-line pl-3 2xl:pl-4"}>
      {onSettings ? (
        <button
          type="button"
          onClick={onSettings}
          className="mono-label whitespace-nowrap rounded-md border border-line px-2 py-1 text-left text-muted hover:border-line-strong hover:text-fg"
        >
          Settings
        </button>
      ) : null}
      <button
        type="button"
        onClick={onAccount}
        aria-label={`Account of ${session?.username ?? ""}: two-factor sign-in, password, sessions`}
        title={session?.role ? `${ROLE_LABEL[session.role]}: two-factor sign-in, password, sessions` : undefined}
        className="mono-label flex items-center gap-1.5 whitespace-nowrap rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
      >
        <svg aria-hidden viewBox="0 0 16 16" className="h-3 w-3 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.5">
          <circle cx="8" cy="5.5" r="2.75" />
          <path d="M2.75 14c.6-2.9 2.7-4.25 5.25-4.25S12.65 11.1 13.25 14" />
        </svg>
        <span className="min-w-0 max-w-[12rem] truncate normal-case">{session?.username}</span>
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

/**
 * What does not fit goes into "More": below 1536 px the sources, below 1280 px also the
 * update note, the assistant, settings, the account and signing out. A disclosure (not an ARIA menu):
 * its entries are plain buttons in the tab order; Escape and a click outside close it.
 */
function MoreMenu({ children, alert }: { children: (close: () => void) => ReactNode; alert: boolean }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => {
      window.removeEventListener("mousedown", close);
    };
  }, [open]);
  return (
    <div
      ref={root}
      className="relative 2xl:hidden"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open) return;
        event.stopPropagation();
        setOpen(false);
        trigger.current?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-expanded={open}
        aria-controls={id}
        aria-label={alert ? "More: a source cannot be read" : "More"}
        title="Sources, assistant, settings and account"
        onClick={() => {
          setOpen((v) => !v);
        }}
        className="relative flex h-8 w-8 items-center justify-center rounded-md border border-line text-muted hover:border-line-strong hover:text-fg aria-expanded:border-line-strong aria-expanded:text-fg"
      >
        <svg aria-hidden viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M2.5 4h11M2.5 8h11M2.5 12h11" />
        </svg>
        {alert ? <span aria-hidden className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full bg-down ring-2 ring-bg" /> : null}
      </button>
      {open ? (
        <div
          id={id}
          className="absolute right-0 top-full z-30 mt-2 max-h-[80svh] w-72 max-w-[calc(100vw-1.5rem)] space-y-3 overflow-y-auto rounded-lg border border-line-strong bg-raised p-3 shadow-[0_20px_60px_-20px_rgb(0_0_0/0.9)]"
        >
          {children(() => {
            setOpen(false);
          })}
        </div>
      ) : null}
    </div>
  );
}

function AssistantButton({ assistant, onDone }: { assistant: { open: boolean; toggle: () => void }; onDone?: () => void }) {
  return (
    <button
      type="button"
      onClick={() => {
        assistant.toggle();
        onDone?.();
      }}
      aria-pressed={assistant.open}
      aria-keyshortcuts="A"
      title="Assistant (A)"
      className="mono-label flex items-center gap-1.5 whitespace-nowrap rounded-md border border-line px-2.5 py-1 text-muted hover:border-line-strong hover:text-fg aria-pressed:border-ember/60 aria-pressed:text-fg"
    >
      <span aria-hidden className="inline-block h-1.5 w-1.5 rounded-full bg-ember" />
      Assistant
    </button>
  );
}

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
  const failing = useSources().data?.some((s) => s.last_sync_error) ?? false;
  return (
    // One row from 768 px; below, the view switch takes a second row of its own. Never
    // wider than the screen: what does not fit is under "More".
    <header className="flex shrink-0 flex-wrap items-center gap-x-1.5 gap-y-2 border-b border-line px-3 py-2 md:h-12 md:flex-nowrap md:gap-x-3 md:px-4 md:py-0 2xl:gap-x-4">
      <Wordmark />
      <div
        role="group"
        aria-label="View"
        className="order-last flex w-full rounded-md border border-line p-0.5 md:order-none md:w-auto"
      >
        {(["city", "3d", "list", "audit"] as const).map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={view === v}
            disabled={(v === "3d" || v === "city") && !canRender3d}
            onClick={() => {
              onView(v);
            }}
            className="mono-label flex-1 rounded px-2 py-1 text-muted aria-pressed:bg-elev aria-pressed:text-fg disabled:opacity-40 md:flex-none lg:px-2.5"
          >
            {VIEW_LABEL[v]}
          </button>
        ))}
      </div>
      <div className="ml-auto flex min-w-0 items-center gap-1.5 md:ml-0 md:gap-3">
        {can.change ? (
          <button
            type="button"
            onClick={onAdd}
            aria-keyshortcuts="N"
            title="Add (N)"
            className="flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md bg-ember px-2.5 text-sm font-medium text-bg hover:brightness-110"
          >
            <span aria-hidden>+</span>
            <span className="sr-only sm:not-sr-only">Add</span>
          </button>
        ) : null}
        <button
          type="button"
          onClick={onPalette}
          aria-keyshortcuts="Control+K Meta+K"
          title={`Search or run (${MOD}K)`}
          className="flex h-8 items-center gap-2 whitespace-nowrap rounded-md border border-line px-2 text-left text-sm text-faint hover:border-line-strong hover:text-muted md:px-2.5 lg:w-48 2xl:w-56"
        >
          <svg aria-hidden viewBox="0 0 16 16" className="h-3.5 w-3.5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="7" cy="7" r="4.25" />
            <path d="m10.25 10.25 3.25 3.25" />
          </svg>
          <span className="sr-only flex-1 md:not-sr-only">Search<span className="hidden lg:inline"> or run…</span></span>
          <kbd className="hidden font-mono text-[11px] lg:inline">{MOD}K</kbd>
        </button>
        <SimulationMenu />
        <AlertBell onSettings={onAlertSettings} />
      </div>
      <div className="flex shrink-0 items-center gap-1.5 md:ml-auto md:gap-3">
        <div className="hidden min-w-0 items-center gap-3 xl:flex 2xl:gap-4">
          {can.admin ? <UpdateNote /> : null}
          <div className="hidden min-w-0 2xl:block">
            <SourcesStatus />
          </div>
          {assistant ? <AssistantButton assistant={assistant} /> : null}
          <UserMenu onSettings={onSettings} onAccount={onAccount} />
        </div>
        <MoreMenu alert={failing}>
          {(close) => (
            <>
              {can.admin ? (
                <div className="xl:hidden">
                  <UpdateNote />
                </div>
              ) : null}
              <SourcesStatus stacked />
              <div className="flex flex-col items-stretch gap-2 border-t border-line pt-3 xl:hidden">
                {assistant ? <AssistantButton assistant={assistant} onDone={close} /> : null}
                <UserMenu
                  stacked
                  onSettings={
                    onSettings
                      ? () => {
                          close();
                          onSettings();
                        }
                      : null
                  }
                  onAccount={() => {
                    close();
                    onAccount();
                  }}
                />
              </div>
            </>
          )}
        </MoreMenu>
      </div>
    </header>
  );
}
