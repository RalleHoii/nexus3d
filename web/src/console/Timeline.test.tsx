import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { TimelineEvent } from "../api/client";
import { describeEvent } from "./describeEvent";
import { signedIn } from "../test/session";
import { Timeline, TimelineList } from "./Timeline";
import { dayLabel, grouped, merged } from "./timelineText";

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

  it("shows what changed at one moment as one row that opens", () => {
    const change = (id: string, name: string, to: "down" | "unknown") => ({
      ...event, id, kind: "status_changed" as const, resource_id: id, resource_name: name, from_status: "healthy" as const, to_status: to,
    });
    const opened = { ...event, id: "o1", kind: "incident_opened" as const, incident_id: "i1", detail: "Nexus3d cannot reach its targets" };
    const later = { ...change("x9", "nginx", "down"), at: "2026-01-15T23:45:00Z" };
    const selected: string[] = [];
    render(
      <TimelineList
        events={[later, change("c4", "shop", "unknown"), change("c3", "blog", "unknown"), change("c2", "mail", "down"), change("c1", "redis", "unknown"), opened]}
        onSelectResource={(id) => selected.push(id)}
        onSelectIncident={() => undefined}
        timeZone="UTC"
      />,
    );
    const row = screen.getByRole("button", { name: /4 status changes: shop, blog, mail, …/ });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText("redis: healthy → unknown")).toBeNull();
    expect(screen.getByText("nginx: healthy → down")).toBeTruthy(); // a quarter hour later: its own row
    expect(screen.getByText("Incident opened: Nexus3d cannot reach its targets")).toBeTruthy();
    fireEvent.click(row);
    expect(row.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(screen.getByText("redis: healthy → unknown"));
    expect(selected).toEqual(["c1"]);
    fireEvent.click(row);
    expect(screen.queryByText("redis: healthy → unknown")).toBeNull();
  });

  it("keeps two changes of one moment as rows of their own", () => {
    const change = (id: string) => ({ ...event, id, kind: "status_changed" as const, resource_name: id, from_status: "healthy" as const, to_status: "down" as const });
    expect(grouped([change("a"), change("b")]).map((i) => i.kind)).toEqual(["event", "event"]);
    expect(grouped([change("a"), change("b"), change("c")]).map((i) => i.kind)).toEqual(["group"]);
    expect(grouped([change("a"), event, change("b"), change("c")]).map((i) => i.kind)).toEqual(["event", "event", "event", "event"]);
  });

  it("names the day of each run of events", () => {
    const now = new Date("2026-01-16T10:00:00Z");
    expect(dayLabel("2026-01-16T08:00:00Z", now, "UTC")).toBe("Today");
    expect(dayLabel("2026-01-15T08:00:00Z", now, "UTC")).toBe("Yesterday");
    expect(dayLabel("2026-01-12T08:00:00Z", now, "UTC")).toMatch(/12/);
    expect(merged([event], [event, { ...event, id: "e0" }]).map((e) => e.id)).toEqual(["e1", "e0"]);
    // Review: the first hour after a 23-hour day (daylight saving time began).
    const afterShortDay = new Date("2026-03-29T22:30:00Z"); // 00:30 on 30 March in Zurich
    expect(dayLabel("2026-03-29T10:00:00Z", afterShortDay, "Europe/Zurich")).toBe("Yesterday");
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

  it("keeps what moves off the live page after loading older events", async () => {
    // Minutes apart: changes of one moment would share a row.
    const minute: Record<string, string> = { a0: "00", b1: "10", b2: "20", c1: "30" };
    const at = (id: string) => ({ ...event, id, at: `2026-01-15T22:${minute[id] ?? "00"}:00Z`, kind: "status_changed" as const, resource_name: id, from_status: "healthy" as const, to_status: "down" as const });
    let live = { items: [at("b2"), at("b1")], next_cursor: "b1" };
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        if (url === "/api/v1/events?limit=100") return Promise.resolve(Response.json(live));
        if (url === "/api/v1/events?limit=100&cursor=b1") return Promise.resolve(Response.json({ items: [at("a0")], next_cursor: null }));
        return Promise.resolve(new Response(null, { status: 404 }));
      }),
    );
    const client = signedIn();
    render(
      <QueryClientProvider client={client}>
        <Timeline onSelectResource={() => undefined} onSelectIncident={() => undefined} />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Load older" }));
    await screen.findByText(/^a0:/);
    live = { items: [at("c1"), at("b2")], next_cursor: "b2" }; // b1 falls off the live page
    await client.invalidateQueries({ queryKey: ["events"] });
    await screen.findByText(/^c1:/);
    expect(screen.getByText(/^b1:/)).toBeDefined();
    expect(screen.getAllByText(/^b2:/)).toHaveLength(1);
  });
});
