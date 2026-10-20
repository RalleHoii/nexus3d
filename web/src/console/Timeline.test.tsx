import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { TimelineEvent } from "../api/client";
import { describeEvent } from "./describeEvent";
import { TimelineList } from "./Timeline";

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

afterEach(cleanup);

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
});
