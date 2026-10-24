import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Resource } from "../api/client";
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
    last_seen_at: "2026-01-15T12:00:00Z",
  };
}

afterEach(cleanup);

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
});
