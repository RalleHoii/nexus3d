import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import { reload } from "../api/refresh";
import { ROLE_LABEL } from "../auth/session";
import { errorText, inputClass } from "../settings/save";
import { Dialog } from "../ui/Dialog";
import { localTime, timeAgo } from "../ui/time";
import { ACCOUNT_TABS, type AccountTab, browserOf } from "./factors";
import { SecondFactorsPanel } from "./SecondFactors";
import { MyTheme } from "../theme/AppearancePanels";
import { BUILD } from "../build";

const TABS = ACCOUNT_TABS;
type Tab = AccountTab;

function PasswordTab() {
  const client = useQueryClient();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const change = useMutation({
    mutationFn: () => api.changePassword(current, next),
    onSuccess: () => {
      setCurrent("");
      setNext("");
      setAgain("");
      reload(client, ["my-sessions"]);
    },
  });
  const mismatch = again.length > 0 && again !== next;
  return (
    <form
      aria-label="Change the password"
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!mismatch) change.mutate();
      }}
    >
      <p className="text-sm text-muted">
        At least 12 characters; a few words are easier to remember than symbols. Your other
        sessions end.
      </p>
      {(
        [
          ["Current password", current, setCurrent, "current-password"],
          ["New password", next, setNext, "new-password"],
          ["New password again", again, setAgain, "new-password"],
        ] as const
      ).map(([label, value, set, auto]) => (
        <label key={label} className="block">
          <span className="mono-label text-faint">{label}</span>
          <input
            type="password"
            required
            autoComplete={auto}
            minLength={label === "Current password" ? 1 : 12}
            value={value}
            onChange={(e) => { set(e.target.value); }}
            className={`mt-1 ${inputClass}`}
          />
        </label>
      ))}
      {mismatch ? <p className="text-sm text-degraded">The new passwords differ.</p> : null}
      {change.error ? (
        <p role="alert" className="text-sm text-down">{errorText(change.error)}</p>
      ) : null}
      <div className="flex items-center gap-3">
        <button type="submit" disabled={change.isPending || mismatch} className="rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60">
          Change password
        </button>
        {change.isSuccess ? <span className="mono-label text-healthy">Changed</span> : null}
      </div>
    </form>
  );
}

function SessionsTab() {
  const client = useQueryClient();
  const { data } = useQuery({ queryKey: ["my-sessions"], queryFn: ({ signal }) => api.mySessions(signal) });
  const end = useMutation({
    mutationFn: api.endMySession,
    onSuccess: () => {
      reload(client, ["my-sessions"]);
    },
  });
  if (!data) return <p className="text-sm text-muted">Loading…</p>;
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">Where this account is signed in. End what you do not recognise.</p>
      <ul aria-label="Sessions" className="divide-y divide-line rounded-md border border-line">
        {data.map((s) => (
          <li key={s.id} className="flex items-center gap-3 p-3 text-sm">
            <span className="min-w-0 flex-1">
              <span className="block truncate text-fg" title={s.user_agent ?? undefined}>
                {browserOf(s.user_agent)}
                {s.current ? <span className="mono-label ml-2 text-healthy">this one</span> : null}
              </span>
              <span className="block text-faint">
                from {s.client ?? "unknown"} · started{" "}
                <time dateTime={s.created_at} title={localTime(s.created_at)}>{timeAgo(s.created_at)}</time>
                {s.last_seen_at ? ` · last used ${timeAgo(s.last_seen_at)}` : ""}
              </span>
            </span>
            {!s.current && (
              <button
                type="button"
                disabled={end.isPending}
                onClick={() => { end.mutate(s.id); }}
                className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:text-down"
              >
                End
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Link the provider identity that signs this account in (ADR 0033), or unlink it. */
function SingleSignOn({ name, linked }: { name: string; linked: boolean }) {
  const client = useQueryClient();
  const unlink = useMutation({
    mutationFn: () => api.unlinkSingleSignOn(),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["account"] });
    },
  });
  return (
    <section aria-label="Single sign-on" className="mt-6 border-t border-line pt-4">
      <h3 className="mono-label text-faint">Single sign-on</h3>
      {linked ? (
        <p className="mt-2 flex items-center justify-between gap-3 text-sm">
          <span>Linked with {name}: “Sign in with {name}” signs in this account.</span>
          <button
            type="button"
            disabled={unlink.isPending}
            onClick={() => {
              unlink.mutate();
            }}
            className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
          >
            Unlink
          </button>
        </p>
      ) : (
        <p className="mt-2 flex items-center justify-between gap-3 text-sm text-muted">
          <span>Sign in with {name} instead of the password: link your account there once.</span>
          <a
            href="/api/v1/auth/oidc/start?link=true"
            className="mono-label whitespace-nowrap rounded-md border border-line px-2 py-1 text-fg hover:border-line-strong"
          >
            Link {name}
          </a>
        </p>
      )}
      {unlink.error ? <p role="alert" className="mt-1 text-sm text-down">{errorText(unlink.error)}</p> : null}
    </section>
  );
}

export function AccountDialog({ onClose, initialTab = "Two-factor" }: { onClose: () => void; initialTab?: Tab }) {
  const [tab, setTab] = useState<Tab>(initialTab);
  const { data: account } = useQuery({ queryKey: ["account"], queryFn: ({ signal }) => api.account(signal) });
  return (
    <Dialog label="Account" onClose={onClose} className="max-w-xl">
      <div className="flex items-center justify-between gap-4 border-b border-line p-4">
        <div>
          <p className="text-sm text-fg">{account?.username}</p>
          <p className="mono-label text-faint">
            {account ? ROLE_LABEL[account.role] : ""}
            {account && account.role !== "admin"
              ? account.zones === null
                ? " · all zones"
                : account.zones.length === 0
                  ? " · no zones yet: ask an administrator"
                  : ` · zones: ${account.zones.join(", ")}`
              : ""}
          </p>
        </div>
        <button type="button" data-autofocus onClick={onClose} aria-label="Close account" className="rounded p-1 text-muted hover:bg-elev hover:text-fg">
          ✕
        </button>
      </div>
      <div className="border-b border-line px-4 py-2">
        <div role="tablist" aria-label="Account sections" className="inline-flex rounded-md border border-line p-0.5">
          {TABS.map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={t === tab}
              onClick={() => { setTab(t); }}
              className="mono-label rounded px-2.5 py-1 text-muted aria-selected:bg-elev aria-selected:text-fg"
            >
              {t}
            </button>
          ))}
        </div>
      </div>
      <div role="tabpanel" className="max-h-[70svh] overflow-y-auto p-5">
        {tab === "Two-factor" ? (
          <SecondFactorsPanel />
        ) : tab === "Password" ? (
          <>
            <PasswordTab />
            {account?.sso_name ? <SingleSignOn name={account.sso_name} linked={account.sso_linked} /> : null}
          </>
        ) : tab === "Appearance" ? (
          <MyTheme />
        ) : (
          <SessionsTab />
        )}
      </div>
      <p className="mono-label border-t border-line px-5 py-2 text-faint" title="When this console was built">
        Build {BUILD.time ? localTime(BUILD.time) : "unknown"}
        {BUILD.commit ? ` · ${BUILD.commit}` : ""}
      </p>
    </Dialog>
  );
}
