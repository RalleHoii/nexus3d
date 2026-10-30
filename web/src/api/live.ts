/** Whether the live event stream is connected (product review: fewer refreshes). While it
 * is, what it reports is fetched again on its events, and polling is only a slow
 * safety net; without it, polling is the way to stay current. */
export const REFRESH_MS = 15_000;
export const LIVE_REFRESH_MS = 60_000;

let connected = false;

export function setLive(value: boolean): void {
  connected = value;
}

/** The polling interval of a query the event stream covers. */
export function liveInterval(): number {
  return connected ? LIVE_REFRESH_MS : REFRESH_MS;
}
