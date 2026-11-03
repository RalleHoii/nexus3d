import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Resource, Scenario, Source, Topology } from "../api/client";
import { signedIn } from "../test/session";
import { ScenarioEditor } from "./Scenarios";

function resource(id: string, name: string): Resource {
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
    flapping: false, unconfirmed: false,
    last_seen_at: "2026-01-15T12:00:00Z",
  };
}

const topology: Topology = {
  generated_at: "2026-01-15T12:00:00Z",
  resources: [resource("1", "postgres"), resource("2", "shop-api")],
  relations: [],
  truncated: false,
};
const sources = [{ id: "s1", name: "demo", kind: "mock" }] as unknown as Source[];

const existing: Scenario = {
  name: "old",
  title: "Old one",
  description: null,
  duration: 300,
  steps: [{ at: 0, resource: "gone/nas", status: "down", detail: null }],
};

let saved: unknown = null;
let answer: Response | null = null;

beforeEach(() => {
  saved = null;
  answer = null;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/scenarios" && init?.method === "PUT") {
        saved = JSON.parse(init.body as string);
        return Promise.resolve(answer ?? Response.json((saved as { scenarios: Scenario[] }).scenarios));
      }
      if (url === "/api/v1/scenarios") return Promise.resolve(Response.json([existing]));
      if (url === "/api/v1/topology") return Promise.resolve(Response.json(topology));
      if (url === "/api/v1/sources") return Promise.resolve(Response.json(sources));
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open(onClose = vi.fn()) {
  render(
    <QueryClientProvider client={signedIn()}>
      <ScenarioEditor onClose={onClose} />
    </QueryClientProvider>,
  );
  return onClose;
}

describe("ScenarioEditor", () => {
  it("adds a scenario with steps on resources of the inventory and saves all", async () => {
    const onClose = open();
    // A step naming a resource no longer there stays visible as such.
    expect((await screen.findByRole("option", { name: "gone/nas (not in the inventory)" })).getAttribute("value")).toBe(
      "gone/nas",
    );
    fireEvent.click(screen.getByRole("button", { name: "New scenario" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Title" }), { target: { value: "Database chain" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "db-chain" } });
    const steps = screen.getByRole("table", { name: "Steps" });
    fireEvent.change(within(steps).getByRole("combobox", { name: "Step 1: resource" }), {
      target: { value: "demo/postgres" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add step" }));
    fireEvent.change(within(steps).getByRole("combobox", { name: "Step 2: resource" }), {
      target: { value: "demo/shop-api" },
    });
    fireEvent.change(within(steps).getByRole("combobox", { name: "Step 2: becomes" }), {
      target: { value: "degraded" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Save scenarios" }));

    await waitFor(() => {
      expect(onClose).toHaveBeenCalled();
    });
    expect(saved).toEqual({
      scenarios: [
        existing,
        {
          name: "db-chain",
          title: "Database chain",
          description: null,
          duration: 600,
          steps: [
            { at: 0, resource: "demo/postgres", status: "down", detail: null },
            { at: 60, resource: "demo/shop-api", status: "degraded", detail: null },
          ],
        },
      ],
    });
  });

  it("refuses duplicate names and shows what the server refuses", async () => {
    const onClose = open();
    await screen.findByRole("option", { name: "postgres (lab)" });
    fireEvent.click(screen.getByRole("button", { name: "New scenario" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "old" } });
    fireEvent.click(screen.getByRole("button", { name: "Save scenarios" }));
    expect(screen.getByRole("alert").textContent).toBe("Every scenario needs its own name.");
    expect(saved).toBeNull();

    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "new" } });
    answer = Response.json(
      { title: "Unprocessable", status: 422, detail: "Not in the inventory or not in your area: gone/nas" },
      { status: 422, headers: { "content-type": "application/problem+json" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Save scenarios" }));

    expect((await screen.findByRole("alert")).textContent).toContain("gone/nas");
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("closing the editor", () => {
  it("asks once before unsaved changes are discarded", async () => {
    const onClose = open();
    await screen.findByRole("option", { name: "postgres (lab)" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalledTimes(1); // nothing changed: closes at once

    cleanup();
    const second = open();
    await screen.findByRole("option", { name: "postgres (lab)" });
    fireEvent.change(screen.getByRole("textbox", { name: "Title" }), { target: { value: "Changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(second).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toContain("Unsaved changes");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(second).toHaveBeenCalledTimes(1);
  });
});
