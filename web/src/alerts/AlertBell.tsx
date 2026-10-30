import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { type Alert, api, type Silence } from "../api/client";
import { useOpenIncidents, useZones } from "../api/queries";
import { liveInterval } from "../api/live";
import { reload } from "../api/refresh";
import { useCan } from "../auth/session";
import { errorText, inputClass } from "../settings/save";
import { linkFor } from "../console/link";
import { useIncidentNotifications, useNotifySetting } from "./notify";
import { pushTestText } from "./push";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeAgo } from "../ui/time";


const small =
  "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";

function useAlerts(state: "open" | "resolved") {
  return useQuery({
    queryKey: ["alerts", state],
    queryFn: ({ signal }) => api.alerts(state, signal),
    refetchInterval: liveInterval,
  });
}

function stateLabel(alert: Alert): string {
  if (alert.state === "pending") return "pending";
  if (alert.state === "resolved") return "resolved";
  if (alert.silenced) return "silenced";
  return alert.acknowledged_at ? "acknowledged" : "firing";
}

function PushTest() {
  const [result, setResult] = useState<string | null>(null);
  const test = useMutation({
    mutationFn: () => api.testPush(),
    onSuccess: (r) => {
      setResult(pushTestText(r));
    },
  });
  return (
    <div className="flex flex-wrap items-center gap-2 px-2 pb-1">
      <button type="button" className={small} disabled={test.isPending} onClick={() => { setResult(null); test.mutate(); }}>
        {test.isPending ? "Sending…" : "Send a test notification"}
      </button>
      {result ? <span role="status" className="text-xs text-muted">{result}</span> : null}
      {test.error ? <span className="text-xs text-down">{errorText(test.error)}</span> : null}
    </div>
  );
}

function AlertItem({ alert, canAct }: { alert: Alert; canAct: boolean }) {
  const client = useQueryClient();
  const ack = useMutation({
    mutationFn: () => api.acknowledgeAlert(alert.id),
    onSuccess: () => {
      reload(client, ["alerts"]);
    },
  });
  const label = stateLabel(alert);
  // Its incident, or the one resource it is about, opens in the console.
  const only = alert.resource_ids.length === 1 ? alert.resource_ids[0] : undefined;
  const target = alert.incident_id
    ? ({ kind: "incident", id: alert.incident_id } as const)
    : only
      ? ({ kind: "resource", id: only } as const)
      : null;
  return (
    <li className="space-y-1 rounded-md px-2 py-2 hover:bg-elev">
      <div className="flex items-start gap-2 text-sm">
        <StatusIcon status={alert.state === "resolved" ? "healthy" : alert.severity} className="mt-1 h-2.5 w-2.5" />
        <span className="min-w-0 flex-1">
          {target ? (
            <a href={linkFor(target)} className="block text-fg underline-offset-2 hover:underline">
              {alert.title}
            </a>
          ) : (
            <span className="block text-fg">{alert.title}</span>
          )}
          <span className="block text-xs text-faint">
            {alert.rule}
            {alert.zones?.length ? ` · ${alert.zones.join(", ")}` : ""} ·{" "}
            <time dateTime={alert.started_at} title={localTime(alert.started_at)}>
              {timeAgo(alert.started_at)}
            </time>
            {alert.simulated ? " · simulated" : ""}
            {alert.acknowledged_by ? ` · acknowledged by ${alert.acknowledged_by}` : ""}
          </span>
        </span>
        <span
          className={`mono-label shrink-0 ${label === "firing" ? "text-down" : label === "pending" ? "text-degraded" : "text-faint"}`}
        >
          {label}
        </span>
      </div>
      {canAct && alert.state !== "resolved" && !alert.acknowledged_at ? (
        <div className="flex gap-2 pl-4">
          <button type="button" className={small} disabled={ack.isPending} onClick={() => { ack.mutate(); }}>
            Acknowledge
          </button>
        </div>
      ) : null}
      {ack.error ? <p role="alert" className="pl-4 text-xs text-down">{errorText(ack.error)}</p> : null}
      {alert.deliveries.some((d) => d.state === "failed") ? (
        <p className="pl-4 text-xs text-down">
          Not delivered:{" "}
          {alert.deliveries
            .filter((d) => d.state === "failed")
            .map((d) => `${d.channel ?? "?"} (${d.error ?? "error"})`)
            .join(", ")}
        </p>
      ) : null}
    </li>
  );
}

function Silences({ zones, canAct }: { zones: string[]; canAct: boolean }) {
  const client = useQueryClient();
  const { data } = useQuery({ queryKey: ["silences"], queryFn: ({ signal }) => api.silences(signal) });
  const [zone, setZone] = useState("");
  const [minutes, setMinutes] = useState(60);
  const [reason, setReason] = useState("");
  const add = useMutation({
    mutationFn: () => api.addSilence({ zone, reason: reason.trim(), minutes }),
    onSuccess: () => {
      setReason("");
      reload(client, ["silences", "alerts"]);
    },
  });
  const end = useMutation({
    mutationFn: (silence: Silence) => api.endSilence(silence.id),
    onSuccess: () => {
      reload(client, ["silences", "alerts"]);
    },
  });
  const silences = data ?? [];
  return (
    <section aria-label="Silences" className="space-y-2 border-t border-line px-2 pt-3">
      <h3 className="mono-label text-faint">Maintenance windows</h3>
      {silences.length === 0 ? <p className="text-xs text-faint">Nothing is muted.</p> : null}
      <ul className="space-y-1">
        {silences.map((s) => (
          <li key={s.id} className="flex items-center gap-2 text-xs">
            <span className="min-w-0 flex-1 text-muted">
              <span className="text-fg">{s.zone ?? s.resource_name ?? "a resource"}</span> until{" "}
              {localTime(s.ends_at)} · {s.reason} · by {s.created_by}
            </span>
            {canAct ? (
              <button type="button" className={small} onClick={() => { end.mutate(s); }}>
                End
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      {canAct && zones.length > 0 ? (
        <form
          aria-label="Mute a zone"
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <label className="text-xs">
            <span className="mono-label block text-faint">Zone</span>
            <select
              required
              aria-label="Zone"
              value={zone}
              onChange={(e) => { setZone(e.target.value); }}
              className="mt-1 rounded-md border border-line bg-bg px-2 py-1 text-sm"
            >
              <option value="" disabled>
                Choose…
              </option>
              {zones.map((z) => (
                <option key={z} value={z}>
                  {z}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="mono-label block text-faint">For</span>
            <select
              aria-label="Muted for"
              value={minutes}
              onChange={(e) => { setMinutes(Number(e.target.value)); }}
              className="mt-1 rounded-md border border-line bg-bg px-2 py-1 text-sm"
            >
              {[
                [30, "30 minutes"],
                [60, "1 hour"],
                [240, "4 hours"],
                [1440, "1 day"],
                [10080, "7 days"],
              ].map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="min-w-32 flex-1 text-xs">
            <span className="mono-label block text-faint">Reason</span>
            <input
              required
              maxLength={200}
              value={reason}
              onChange={(e) => { setReason(e.target.value); }}
              className={`mt-1 ${inputClass} py-1`}
            />
          </label>
          <button type="submit" disabled={add.isPending} className={small}>
            Mute
          </button>
          {add.error ? <p role="alert" className="w-full text-xs text-down">{errorText(add.error)}</p> : null}
        </form>
      ) : null}
    </section>
  );
}

/** The bell in the header: open alerts, acknowledge, history, maintenance windows. */
export function AlertBell({ onSettings }: { onSettings: (() => void) | null }) {
  const can = useCan();
  // Notifications of this browser for new incidents, while the console is open.
  const notify = useNotifySetting();
  // With push, the service worker shows them (also with the tab closed): not twice.
  useIncidentNotifications(useOpenIncidents().data, notify.on && !notify.push);
  const zones = (useZones().data ?? []).map((z) => z.name);
  const open = useAlerts("open").data ?? [];
  const [shown, setShown] = useState(false);
  const [history, setHistory] = useState(false);
  const resolved = useQuery({
    queryKey: ["alerts", "resolved"],
    queryFn: ({ signal }) => api.alerts("resolved", signal),
    enabled: shown && history,
  }).data;
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const firing = open.filter((a) => a.state === "firing" && !a.acknowledged_at).length;

  useEffect(() => {
    if (!shown) return;
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setShown(false);
    };
    window.addEventListener("mousedown", close);
    return () => {
      window.removeEventListener("mousedown", close);
    };
  }, [shown]);

  return (
    <div
      ref={root}
      className="relative"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !shown) return;
        event.stopPropagation();
        setShown(false);
        trigger.current?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-expanded={shown}
        aria-controls="alert-panel"
        aria-label={firing > 0 ? `Alerts: ${String(firing)} firing` : "Alerts"}
        onClick={() => {
          setShown((v) => !v);
        }}
        className={`flex h-8 items-center gap-1.5 rounded-md border px-1.5 sm:px-2 ${firing > 0 ? "border-down/60 text-down" : "border-line text-muted hover:border-line-strong hover:text-fg"}`}
      >
        <svg aria-hidden viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M4 11.5V7a4 4 0 0 1 8 0v4.5l1.25 1.25H2.75z" />
          <path d="M6.5 14a1.5 1.5 0 0 0 3 0" />
        </svg>
        {firing > 0 ? <span className="mono-label">{firing}</span> : null}
      </button>
      {shown ? (
        <div
          id="alert-panel"
          role="dialog"
          aria-label="Alerts"
          className="fixed inset-x-0 bottom-0 z-30 max-h-[70svh] overflow-y-auto md:absolute md:inset-x-auto md:bottom-auto md:right-0 md:top-full md:mt-2 md:w-[26rem] rounded-lg border border-line-strong bg-raised p-2 shadow-[0_20px_60px_-20px_rgb(0_0_0/0.9)]"
        >
          <div className="flex items-center justify-between px-2 pb-2 pt-1">
            <div role="group" aria-label="Which alerts" className="flex rounded-md border border-line p-0.5">
              {(["Open", "History"] as const).map((label) => (
                <button
                  key={label}
                  type="button"
                  aria-pressed={(label === "History") === history}
                  onClick={() => { setHistory(label === "History"); }}
                  className="mono-label rounded px-2 py-0.5 text-muted aria-pressed:bg-elev aria-pressed:text-fg"
                >
                  {label}
                </button>
              ))}
            </div>
            {onSettings ? (
              <button type="button" className="mono-label text-muted hover:text-fg" onClick={() => { setShown(false); onSettings(); }}>
                Rules and channels…
              </button>
            ) : null}
          </div>
          {history ? (
            <ul aria-label="Resolved alerts" className="space-y-0.5">
              {(resolved ?? []).length === 0 ? <li className="px-2 py-2 text-sm text-faint">Nothing resolved yet.</li> : null}
              {(resolved ?? []).map((a) => (
                <AlertItem key={a.id} alert={a} canAct={false} />
              ))}
            </ul>
          ) : (
            <ul aria-label="Open alerts" className="space-y-0.5">
              {open.length === 0 ? (
                <li className="px-2 py-2 text-sm text-faint">
                  No open alerts.
                  {onSettings ? " Rules decide what is sent where." : ""}
                </li>
              ) : null}
              {open.map((a) => (
                <AlertItem key={a.id} alert={a} canAct={can.change} />
              ))}
            </ul>
          )}
          <Silences zones={zones} canAct={can.change} />
          {notify.supported ? (
            <label className="flex items-center gap-2 border-t border-line px-2 pb-1 pt-3 text-sm text-muted">
              <input
                type="checkbox"
                checked={notify.on}
                onChange={(e) => {
                  notify.set(e.target.checked);
                }}
                className="accent-[var(--ember)]"
              />
              Notify me in this browser when an incident opens{notify.push ? " (also with the console closed)" : ""}
              {notify.denied ? <span className="text-xs text-down">(blocked in the browser's site settings)</span> : null}
            </label>
          ) : null}
          {notify.push ? <PushTest /> : null}
        </div>
      ) : null}
    </div>
  );
}
