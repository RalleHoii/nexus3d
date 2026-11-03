import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { ResourceDetail } from "../api/client";
import { signedIn } from "../test/session";
import { DetailPanel } from "./DetailPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const shop: ResourceDetail = {
  id: "r1", source_id: "s1", external_id: "site:shop", type: "website", name: "shop.example", zone: "websites",
  attributes: {}, status: "degraded", stale: false, simulated: false, flapping: false, unconfirmed: true,
  last_seen_at: "2026-11-01T15:46:00Z", tags: [], relations_out: [], relations_in: [],
  signals: [{
    signal: "http", status: "degraded", reported_status: "degraded", stale: false, unconfirmed: true,
    observed_at: "2026-11-01T15:46:00Z", collected_at: "2026-11-01T15:46:00Z", ttl_seconds: 180, simulated: false,
    detail: "not confirmed yet, 1 of 2 checks failed: connection refused",
  }],
} as unknown as ResourceDetail;

it("says that a failure is not confirmed yet and lists the last checks", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url === "/api/v1/resources/r1") return Promise.resolve(Response.json(shop));
      if (url === "/api/v1/resources/r1/checks") {
        return Promise.resolve(Response.json([
          { at: "2026-11-01T15:46:03Z", signal: "http", status: "down", detail: "connection refused", milliseconds: 4, retried: true },
          { at: "2026-11-01T15:45:30Z", signal: "http", status: "healthy", detail: "HTTP 200 in 85 ms", milliseconds: 85, retried: false },
        ]));
      }
      return Promise.resolve(Response.json(url.includes("history") ? { day: [], availability: {}, load: [] } : []));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <DetailPanel resourceId="r1" byId={new Map()} onSelect={vi.fn()} onInvestigation={vi.fn()} onClose={vi.fn()} />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("unconfirmed")).toBeDefined();
  const checks = await screen.findByRole("list", { name: "Last checks" });
  const items = within(checks).getAllByRole("listitem");
  expect(items).toHaveLength(2);
  expect(items[0]?.textContent).toContain("2nd try");
  expect(items[0]?.textContent).toContain("connection refused");
  expect(items[1]?.textContent).toContain("85 ms");
});
