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

const signal = { stale: false, unconfirmed: false, observed_at: "2026-11-03T10:00:00Z", collected_at: "2026-11-03T10:00:00Z", ttl_seconds: 60, simulated: false };

const mgmt01: ResourceDetail = {
  id: "g1", source_id: "pve", external_id: "lxc/100", type: "vm", name: "mgmt01", zone: "pve",
  attributes: { cores: 2, docker: "27.3.1", containers: 12 }, status: "degraded", stale: false, simulated: false,
  flapping: false, unconfirmed: false, last_seen_at: "2026-11-03T10:00:00Z", tags: [], relations_out: [], relations_in: [],
  parts: [{ id: "h1", source_id: "dock", external_id: "host", type: "host", name: "mgmt01" }],
  signals: [
    { ...signal, signal: "state", status: "healthy", reported_status: "healthy", detail: "running", part_id: null },
    { ...signal, signal: "daemon", status: "degraded", reported_status: "unknown", stale: true, detail: "Docker on it cannot be read", part_id: "h1" },
  ],
} as unknown as ResourceDetail;

it("shows a Docker host on its guest as one resource with both sources", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url === "/api/v1/resources/g1") return Promise.resolve(Response.json(mgmt01));
      if (url === "/api/v1/sources") {
        return Promise.resolve(Response.json([
          { id: "pve", name: "pve", kind: "proxmox", capabilities: [], last_sync_at: null, last_sync_error: null, last_sync_detail: null },
          { id: "dock", name: "docker-mgmt01", kind: "docker", capabilities: [], last_sync_at: null, last_sync_error: "unreachable", last_sync_detail: null },
        ]));
      }
      return Promise.resolve(Response.json(url.includes("history") ? { day: [], availability: {}, load: [] } : []));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <DetailPanel resourceId="g1" byId={new Map()} onSelect={vi.fn()} onInvestigation={vi.fn()} onClose={vi.fn()} />
    </QueryClientProvider>,
  );
  const sources = await screen.findByRole("list", { name: "Sources" });
  expect(within(sources).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "pve · lxc/100",
    "docker-mgmt01 · host (mgmt01)",
  ]);
  expect(await screen.findByText("via docker-mgmt01")).toBeDefined();
  expect(screen.getByText("Docker on it cannot be read")).toBeDefined();
  expect(screen.getByText("27.3.1")).toBeDefined();
});
