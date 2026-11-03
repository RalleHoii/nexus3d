import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { IncidentDetail } from "../api/client";
import { signedIn } from "../test/session";
import { IncidentPanel } from "./IncidentPanel";

const member = (id: string, name: string) => ({
  resource_id: id,
  resource_name: name,
  role: "affected" as const,
  status: "unknown" as const,
  joined_at: "2026-11-03T09:00:00Z",
});

const outage: IncidentDetail = {
  id: "i1",
  title: "Nexus3d cannot reach its targets",
  state: "open",
  severity: "down",
  simulated: false,
  opened_at: "2026-11-03T09:00:00Z",
  updated_at: "2026-11-03T09:00:00Z",
  resolved_at: null,
  suspected_origin_id: null,
  member_count: 2,
  cause: "observer",
  members: [member("r1", "shop.example"), member("r2", "redis")],
  impacted_ids: [],
  events: [],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("IncidentPanel", () => {
  it("tells an outage at Nexus3d itself apart: what it could not check, not what failed", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        if (url === "/api/v1/incidents/i1") return Promise.resolve(Response.json(outage));
        if (url.startsWith("/api/v1/diagnoses")) return Promise.resolve(Response.json([]));
        return Promise.resolve(new Response(null, { status: 404 }));
      }),
    );
    render(
      <QueryClientProvider client={signedIn()}>
        <IncidentPanel
          incidentId="i1"
          byId={new Map()}
          onSelectResource={() => undefined}
          onInvestigation={() => undefined}
          onClose={() => undefined}
        />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/The cause is Nexus3d itself/)).toBeTruthy();
    expect(screen.getByText("Could not be checked (2)")).toBeTruthy();
    expect(screen.getByText("redis")).toBeTruthy();
    expect(screen.queryByText("Failing resources")).toBeNull();
    expect(screen.queryByText("No longer failing")).toBeNull();
  });
});
