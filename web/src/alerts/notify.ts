import { useEffect, useRef, useState } from "react";

import type { Incident } from "../api/client";
import { linkFor } from "../console/link";
import { recall, remember } from "../ui/remember";
import { pushSupported, subscribePush, unsubscribePush } from "./push";

const KEY = "notify";

function supported(): boolean {
  return typeof window !== "undefined" && "Notification" in window;
}

/** Whether this browser shows a notification for a new incident, and the switch. */
export function useNotifySetting(): {
  on: boolean;
  supported: boolean;
  denied: boolean;
  /** Push through the browser's push service, also with the console closed (ADR 0034). */
  push: boolean;
  set: (on: boolean) => void;
} {
  const [on, setOn] = useState(
    () => supported() && (recall(KEY) === "on" || recall(KEY) === "push") && Notification.permission === "granted",
  );
  const [push, setPush] = useState(() => recall(KEY) === "push");
  const [denied, setDenied] = useState(() => supported() && Notification.permission === "denied");
  // A subscription holds only as long as the sign-in that made it (ADR 0034): after
  // signing in again, this browser's subscription is handed in again (no prompt, the
  // permission stands).
  const [renew] = useState(() => recall(KEY) === "push");
  useEffect(() => {
    if (!renew || !pushSupported() || Notification.permission !== "granted") return;
    void subscribePush().catch(() => undefined);
  }, [renew]);
  const set = (next: boolean) => {
    if (!next || !supported()) {
      if (push) void unsubscribePush();
      setOn(false);
      setPush(false);
      remember(KEY, null);
      return;
    }
    if (pushSupported()) {
      subscribePush().then(
        (subscribed) => {
          setOn(subscribed);
          setPush(subscribed);
          setDenied(Notification.permission === "denied");
          remember(KEY, subscribed ? "push" : null);
        },
        () => {
          // Push could not be set up (e.g. no service worker over plain HTTP): in the tab.
          setPush(false);
          setOn(Notification.permission === "granted");
          remember(KEY, Notification.permission === "granted" ? "on" : null);
        },
      );
      return;
    }
    void Notification.requestPermission().then((permission) => {
      const granted = permission === "granted";
      setOn(granted);
      setDenied(permission === "denied");
      remember(KEY, granted ? "on" : null);
    });
  };
  return { on, supported: supported(), denied, push, set };
}

/** New incidents in `incidents` (ids not seen before), after the first load. */
export function newIncidents(seen: Set<string> | null, incidents: readonly Incident[]): Incident[] {
  if (seen === null) return [];
  return incidents.filter((i) => !seen.has(i.id));
}

/**
 * While the console is open in a tab in the background, a new incident shows as a
 * notification of the browser; a click opens it. Titles are shown as plain text by
 * the browser; nothing leaves this browser.
 */
export function useIncidentNotifications(incidents: readonly Incident[] | undefined, on: boolean): void {
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    if (!incidents) return;
    const fresh = newIncidents(seen.current, incidents);
    seen.current = new Set([...(seen.current ?? []), ...incidents.map((i) => i.id)]);
    if (!on || !supported() || Notification.permission !== "granted" || !document.hidden) return;
    for (const incident of fresh.slice(0, 3)) {
      const shown = new Notification(`Nexus3d: ${incident.title}`, {
        body: `${incident.severity}${incident.simulated ? " (simulated)" : ""}`,
        tag: incident.id,
      });
      shown.onclick = () => {
        window.focus();
        window.location.hash = linkFor({ kind: "incident", id: incident.id });
        shown.close();
      };
    }
  }, [incidents, on]);
}
