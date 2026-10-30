import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { setLive } from "./live";
import { LIVE_QUERY_KEYS } from "./queries";

const BATCH_MS = 150;

/**
 * Subscribes to the backend's Server-Sent Events and refreshes the live
 * queries when something happens. Bursts of events cause one refresh.
 * EventSource reconnects on its own (the server sends a retry hint).
 */
export function useEventStream(): void {
  const client = useQueryClient();
  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    const source = new EventSource("/api/v1/events/stream");
    let timer: ReturnType<typeof setTimeout> | undefined;
    let connectedBefore = false;
    const refresh = () => {
      if (timer !== undefined) return;
      timer = setTimeout(() => {
        timer = undefined;
        for (const key of LIVE_QUERY_KEYS) void client.invalidateQueries({ queryKey: key });
      }, BATCH_MS);
    };
    source.onmessage = refresh;
    // After a reconnect (backend restart, network drop) events may have been missed.
    source.onopen = () => {
      setLive(true);
      if (connectedBefore) refresh();
      connectedBefore = true;
    };
    // Without the stream, the queries poll fast again: fetched now, they are scheduled
    // with the short interval.
    source.onerror = () => {
      setLive(false);
      refresh();
    };
    return () => {
      clearTimeout(timer);
      setLive(false);
      source.close();
    };
  }, [client]);
}
