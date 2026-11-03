import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Relation, Resource } from "../api/client";
import { ResourceList } from "./ResourceList";

function resource(id: string, name: string, flapping: boolean): Resource {
  return {
    id,
    source_id: "s1",
    external_id: name,
    type: "service",
    name,
    zone: "lab",
    attributes: {},
    status: "healthy",
    stale: false,
    simulated: false,
    flapping,
    unconfirmed: false,
    last_seen_at: "2026-01-15T12:00:00Z",
  };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("ResourceList", () => {
  it("marks what keeps changing (ADR 0029)", () => {
    render(
      <ResourceList
        resources={[resource("1", "redis", true), resource("2", "nginx", false)]}
        selectedId={null}
        onSelect={vi.fn()}
      />,
    );
    const list = screen.getByRole("list", { name: "Resources" });
    const items = within(list).getAllByRole("listitem");
    expect(within(items[0] as HTMLElement).getByText("flapping").getAttribute("title")).toContain("30 minutes");
    expect(within(items[1] as HTMLElement).queryByText("flapping")).toBeNull();
  });

  it("moves the failing time on while the data stays the same", () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(new Date("2026-01-15T12:12:00Z"));
    const down = { ...resource("1", "redis", false), status: "down" as const, failing_since: "2026-01-15T12:00:00Z" };
    render(<ResourceList resources={[down]} selectedId={null} onSelect={vi.fn()} />);
    expect(screen.getByText("down 12 min")).toBeTruthy();
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(screen.getByText("down 13 min")).toBeTruthy();
  });

  it("folds as a tree: node, guest, container (homelab test 2026-11-03)", () => {
    const runsOn = (from: string, to: string): Relation => ({ id: `${from}>${to}`, type: "runs_on", origin: "discovered", from_id: from, to_id: to });
    const down = { ...resource("c2", "radarr", false), status: "down" as const };
    const resources = [
      down,
      resource("node", "srv01", false),
      resource("g1", "mgmt01", false),
      resource("g2", "media01", false),
      { ...resource("c1", "sonarr", false), attributes: { project: "media" } },
      resource("c3", "portainer", false),
    ];
    const relations = [runsOn("g1", "node"), runsOn("g2", "node"), runsOn("c1", "g2"), runsOn("c2", "g2"), runsOn("c3", "g1")];
    render(<ResourceList resources={resources} relations={relations} selectedId={null} onSelect={vi.fn()} />);
    const names = () => within(screen.getByRole("list", { name: "Resources" })).getAllByRole("listitem").map((li) => li.querySelector("[data-resource-id]")?.textContent ?? "");
    // The node open; the guest with a failure open and first; the other folded.
    expect(names().map((t) => t.split(" Service")[0])).toEqual(["srv01", "media01", "radarr", "sonarr", "mgmt01"]);
    expect(names()[3]).toContain("media"); // its Compose project
    expect(names()[4]).toContain("1 on it");
    fireEvent.click(screen.getByRole("button", { name: "Open mgmt01" }));
    expect(names()).toHaveLength(6);
    fireEvent.click(screen.getByRole("button", { name: "Fold srv01" }));
    expect(names()).toHaveLength(1);
    expect(names()[0]).toContain("1 failing on it");
  });
});
