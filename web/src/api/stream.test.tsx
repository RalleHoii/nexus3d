import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { LIVE_REFRESH_MS, liveInterval, REFRESH_MS } from "./live";
import { useEventStream } from "./stream";

class FakeSource {
  static last: FakeSource | null = null;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  closed = false;
  constructor() {
    FakeSource.last = this;
  }
  close() {
    this.closed = true;
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("polls slowly while the live stream is connected and fast again when it drops", () => {
  vi.useFakeTimers();
  vi.stubGlobal("EventSource", FakeSource);
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const { unmount } = renderHook(() => { useEventStream(); }, { wrapper });
  expect(liveInterval()).toBe(REFRESH_MS);
  act(() => {
    FakeSource.last?.onopen?.();
  });
  expect(liveInterval()).toBe(LIVE_REFRESH_MS);
  act(() => {
    FakeSource.last?.onerror?.();
    vi.advanceTimersByTime(200);
  });
  expect(liveInterval()).toBe(REFRESH_MS);
  expect(invalidate).toHaveBeenCalled(); // fetched now, then on the short interval
  act(() => {
    FakeSource.last?.onopen?.();
  });
  unmount();
  expect(liveInterval()).toBe(REFRESH_MS);
  expect(FakeSource.last?.closed).toBe(true);
});
