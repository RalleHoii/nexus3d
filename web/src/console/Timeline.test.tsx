import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { TimelineEvent } from "../api/client";
import { describeEvent } from "./describeEvent";
import { signedIn } from "../test/session";
import { Timeline, TimelineList } from "./Timeline";
import { dayLabel, merged } from "./timelineText";

const event: TimelineEvent = {
  id: "e1",
  at: "2026-01-15T23:30:00Z",
  kind: "sync_failed",
  resource_id: null,
  resource_name: null,
  incident_id: null,
  from_status: null,
  to_status: null,
  detail: "demo: unreachable",
  simulated: false,
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("Timeline", () => {
  it("shows event times in the viewer's time zone", () => {
    render(
      <TimelineList
        events={[event]}
        onSelectResource={() => undefined}
        onSelectIncident={() => undefined}
        timeZone="Pacific/Auckland"
      />,
    );

    const time = screen.getByText("12:30:00");
    expect(time.getAttribute("datetime")).toBe("2026-01-15T23:30:00Z");
  });

  it("describes events in plain words", () => {
    expect(describeEvent(event)).toBe("Sync failed: demo: unreachable");
    expect(
      describeEvent({
        ...event,
        kind: "status_changed",
        resource_name: null,
        from_status: "down",
        to_status: "healthy",
      }),
    ).toBe("Removed resource: down → healthy");
  });

  it("renders events without a target as plain rows, not buttons", () => {
    render(
      <TimelineList
        events={[event, { ...event, id: "e2", incident_id: "i1" }]}
        onSelectResource={() => undefined}
      />,
    );

    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("names the day of each run of events", () => {
    const now = new Date("2026-01-16T10:00:00Z");
    expect(dayLabel("2026-01-16T08:00:00Z", now, "UTC")).toBe("Today");
    expect(dayLabel("2026-01-15T08:00:00Z", now, "UTC")).toBe("Yesterday");
    expect(dayLabel("2026-01-12T08:00:00Z", now, "UTC")).toMatch(/12/);
    expect(merged([event], [event, { ...event, id: "e0" }]).map((e) => e.id)).toEqual(["e1", "e0"]);
  });

  it("loads older events and hides source reads on request", async () => {
    const statusEvent = { ...event, id: "e2", kind: "status_changed" as const, resource_name: "postgres", from_status: "healthy" as const, to_status: "down" as const };
    const asked: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        asked.push(url);
        if (url === "/api/v1/events?limit=100") return Promise.resolve(Response.json({ items: [statusEvent, event], next_cursor: "e1" }));
        if (url === "/api/v1/events?limit=100&cursor=e1") {
          return Promise.resolve(Response.json({ items: [{ ...statusEvent, id: "e3", at: "2026-01-10T08:00:00Z" }], next_cursor: null }));
        }
        return Promise.resolve(new Response(null, { status: 404 }));
      }),
    );
    render(
      <QueryClientProvider client={signedIn()}>
        <Timeline onSelectResource={() => undefined} onSelectIncident={() => undefined} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Sync failed: demo: unreachable")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Load older" }));
    await waitFor(() => {
      expect(screen.getAllByText(/postgres/)).toHaveLength(2);
    });
    expect(screen.queryByRole("button", { name: "Load older" })).toBeNull(); // nothing older left
    fireEvent.click(screen.getByLabelText("Source reads"));
    expect(screen.queryByText("Sync failed: demo: unreachable")).toBeNull();
    expect(window.localStorage.getItem("nexus3d.timeline-syncs")).toBe("hidden");
  });
});
