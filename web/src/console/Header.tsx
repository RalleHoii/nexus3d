import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";

import { api } from "../api/client";
import { listed } from "../api/sources";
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
    <span className="inline-flex items-baseline gap-0.5 text-base font-medium tracking-[-0.01em] sm:text-lg">
      Nexus3d
      <span aria-hidden className="caret inline-block h-[0.18em] w-[0.55em] rounded-[1px] bg-ember" />
    </span>
  );
}

/**
 * The sources at a glance: a quiet dot while every source is read, a red count when one
 * is not; the list (scrollable, any number of sources) opens on click.
 */
function SourcesButton() {
  const { data, isError } = useSources();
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
  if (isError) {
    return (
      <span role="status" className="mono-label flex items-center gap-2 whitespace-nowrap text-down">
        <span aria-hidden className="h-1.5 w-1.5 rounded-[1px] bg-down" />
        <span className="hidden sm:inline">Backend unreachable</span>
        <span className="sm:hidden">Offline</span>
      </span>
    );
  }
  if (!data) return <span className="mono-label hidden text-faint sm:inline">Connecting…</span>;
  const sources = data.filter(listed);
  const failing = sources.filter((s) => s.last_sync_error);
  const label =
    failing.length > 0
      ? `Sources: ${String(failing.length)} of ${String(sources.length)} cannot be read`
      : `Sources: all ${String(sources.length)} read`;
  return (
    <div
      ref={root}
      className="relative"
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
        aria-label={label}
        title={label}
        onClick={() => {
          setOpen((v) => !v);
        }}
        className={`mono-label flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md border px-1.5 sm:px-2 ${
          failing.length > 0
            ? "border-down/60 text-down"
            : "border-transparent text-muted hover:border-line hover:text-fg aria-expanded:border-line"
        }`}
      >
        <span aria-hidden className={`h-2 w-2 rounded-full ${failing.length > 0 ? "bg-down" : "bg-healthy"}`} />
        {failing.length > 0 ? (
          <span>
            {failing.length}
            <span className="hidden 2xl:inline"> of {sources.length}</span>
            <span className="hidden sm:inline"> failing</span>
          </span>
        ) : null}
      </button>
      {open ? (
        <div
          id={id}
          role="dialog"
          aria-label="Sources"
          className="fixed inset-x-0 bottom-0 z-30 max-h-[70svh] overflow-y-auto rounded-lg border border-line-strong bg-raised p-3 shadow-[0_20px_60px_-20px_rgb(0_0_0/0.9)] md:absolute md:inset-x-auto md:bottom-auto md:right-0 md:top-full md:mt-2 md:max-h-[60vh] md:w-96"
        >
          <p className="mono-label mb-2 text-faint">
            {failing.length > 0
              ? `${String(failing.length)} of ${String(sources.length)} sources cannot be read`
              : `All ${String(sources.length)} sources read`}
          </p>
          <ul aria-label="Sources" className="space-y-2">
            {[...failing, ...sources.filter((s) => !s.last_sync_error)].map((source) => (
              <li key={source.id} className="flex items-start gap-2 text-sm">
                <span
                  aria-hidden
                  className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${source.last_sync_error ? "bg-down" : "bg-healthy"}`}
                />
                <span className="min-w-0">
                  <span className="block truncate text-fg">{source.name}</span>
                  <span className={`block text-xs ${source.last_sync_error ? "text-down" : "text-faint"}`}>
                    {source.last_sync_error
                      ? `cannot be read (${source.last_sync_error.replace("_", " ")}): ${
                          source.last_sync_detail ? `${source.last_sync_detail}; ` : ""
                        }${syncHint(source.last_sync_error)}`
                      : source.last_sync_at
                        ? `read ${timeAgo(source.last_sync_at)}`
                        : "not read yet"}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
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
 * What does not fit goes into "More": below 1280 px the update note, the assistant,
 * settings, the account and signing out. A disclosure (not an ARIA menu):
 * its entries are plain buttons in the tab order; Escape and a click outside close it.
 */
function MoreMenu({ children }: { children: (close: () => void) => ReactNode }) {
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
      className="relative xl:hidden"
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
        aria-label="More"
        title="Assistant, settings and account"
        onClick={() => {
          setOpen((v) => !v);
        }}
        className="relative flex h-8 w-7 items-center justify-center rounded-md border border-line sm:w-8 text-muted hover:border-line-strong hover:text-fg aria-expanded:border-line-strong aria-expanded:text-fg"
      >
        <svg aria-hidden viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M2.5 4h11M2.5 8h11M2.5 12h11" />
        </svg>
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
      <div className="ml-auto flex min-w-0 items-center gap-1 sm:gap-1.5 md:ml-0 md:gap-3">
        {can.change ? (
          <button
            type="button"
            onClick={onAdd}
            aria-keyshortcuts="N"
            title="Add (N)"
            className="flex h-8 items-center gap-1.5 whitespace-nowrap rounded-md bg-ember px-2 text-sm font-medium text-bg hover:brightness-110 sm:px-2.5"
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
          className="flex h-8 items-center gap-2 whitespace-nowrap rounded-md border border-line px-1.5 text-left text-sm text-faint hover:border-line-strong hover:text-muted sm:px-2 md:px-2.5 lg:w-48 2xl:w-56"
        >
          <svg aria-hidden viewBox="0 0 16 16" className="h-3.5 w-3.5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="7" cy="7" r="4.25" />
            <path d="m10.25 10.25 3.25 3.25" />
          </svg>
          {/* not-sr-only sets white-space back to normal: kept on one line here. */}
          <span className="sr-only min-w-0 flex-1 truncate md:not-sr-only md:whitespace-nowrap">
            Search<span className="hidden lg:inline"> or run…</span>
          </span>
          <kbd className="hidden font-mono text-[11px] lg:inline">{MOD}K</kbd>
        </button>
        <SimulationMenu />
        <AlertBell onSettings={onAlertSettings} />
      </div>
      <div className="flex shrink-0 items-center gap-1 sm:gap-1.5 md:ml-auto md:gap-3">
        <SourcesButton />
        <div className="hidden min-w-0 items-center gap-3 xl:flex 2xl:gap-4">
          {can.admin ? <UpdateNote /> : null}
          {assistant ? <AssistantButton assistant={assistant} /> : null}
          <UserMenu onSettings={onSettings} onAccount={onAccount} />
        </div>
        <MoreMenu>
          {(close) => (
            <>
              {can.admin ? (
                <div className="xl:hidden">
                  <UpdateNote />
                </div>
              ) : null}
              <div className="flex flex-col items-stretch gap-2">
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
