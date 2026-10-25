import { useEffect, useRef, useState } from "react";

import type { Incident } from "../api/client";
import { linkFor } from "../console/link";
import { recall, remember } from "../ui/remember";

const KEY = "notify";

function supported(): boolean {
  return typeof window !== "undefined" && "Notification" in window;
}

/** Whether this browser shows a notification for a new incident, and the switch. */
export function useNotifySetting(): {
  on: boolean;
  supported: boolean;
  denied: boolean;
  set: (on: boolean) => void;
} {
  const [on, setOn] = useState(() => supported() && recall(KEY) === "on" && Notification.permission === "granted");
  const [denied, setDenied] = useState(() => supported() && Notification.permission === "denied");
  const set = (next: boolean) => {
    if (!next || !supported()) {
      setOn(false);
      remember(KEY, null);
      return;
    }
    void Notification.requestPermission().then((permission) => {
      const granted = permission === "granted";
      setOn(granted);
      setDenied(permission === "denied");
      remember(KEY, granted ? "on" : null);
    });
  };
  return { on, supported: supported(), denied, set };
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
