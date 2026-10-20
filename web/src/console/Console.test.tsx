import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Resource, ResourceDetail, Source, Topology } from "../api/client";
import { Console } from "./Console";

function resource(id: string, name: string, overrides: Partial<Resource> = {}): Resource {
  return {
    id,
    source_id: "s1",
    external_id: name,
    type: "container",
    name,
    zone: "app-vps",
    attributes: {},
    status: "healthy",
    stale: false,
    last_seen_at: "2026-01-15T12:00:00Z",
    ...overrides,
  };
}

const api = resource("1", "shop-api", { type: "service" });
const db = resource("2", "postgres", { type: "database", status: "degraded" });
const grafana = resource("3", "grafana", { status: "unknown", stale: true });

const baseTopology: Topology = {
  generated_at: "2026-01-15T12:00:00Z",
  resources: [api, db, grafana],
  relations: [{ id: "r1", type: "connects_to", origin: "discovered", from_id: "1", to_id: "2" }],
  truncated: false,
};

const sources: Source[] = [
  {
    id: "s1",
    name: "demo",
    kind: "mock",
    capabilities: ["sync_resources"],
    last_sync_at: "2026-01-15T12:00:00Z",
    last_sync_error: null,
  },
];

const apiDetail: ResourceDetail = {
  ...api,
  attributes: { image: "shop-api:1.8.2", note: "<img src=x onerror=alert(1)>" },
  signals: [
    {
      signal: "availability",
      status: "healthy",
      reported_status: "healthy",
      stale: false,
      observed_at: "2026-01-15T11:59:50Z",
      collected_at: "2026-01-15T12:00:00Z",
      ttl_seconds: 120,
      detail: "HTTP 200",
    },
  ],
  relations_out: baseTopology.relations,
  relations_in: [],
};

function respond(body: unknown): Promise<Response> {
  return Promise.resolve(Response.json(body));
}

let topology: Topology = baseTopology;

beforeEach(() => {
  topology = baseTopology;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url === "/api/v1/topology") return respond(topology);
      if (url === "/api/v1/sources") return respond(sources);
      if (url === "/api/v1/resources/1") return respond(apiDetail);
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderConsole() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Console />
    </QueryClientProvider>,
  );
  return client;
}

const details = () => screen.queryByRole("complementary", { name: "Resource details" });

describe("Console", () => {
  it("falls back to the list view without WebGL", async () => {
    renderConsole();

    expect(await screen.findByText(/no WebGL/)).toBeDefined();
    expect(screen.getByRole("button", { name: "Topology" })).toHaveProperty("disabled", true);
  });

  it("lists resources with the most urgent first", async () => {
    renderConsole();

    const list = await screen.findByRole("list", { name: "Resources" });
    const names = within(list)
      .getAllByRole("button")
      .map((b) => b.textContent);
    expect(names[0]).toContain("postgres");
    expect(names[1]).toContain("grafana");
    expect(names[1]).toContain("stale");
  });

  it("filters by status", async () => {
    renderConsole();
    await screen.findByRole("list", { name: "Resources" });

    fireEvent.click(
      within(screen.getByRole("group", { name: "Filter by status" })).getByRole("button", {
        name: /Degraded/,
      }),
    );

    const list = screen.getByRole("list", { name: "Resources" });
    expect(within(list).getAllByRole("button")).toHaveLength(1);
    expect(screen.getByText("1 of 3 resources")).toBeDefined();
  });

  it("shows details, signals and relations of the selected resource", async () => {
    renderConsole();
    fireEvent.click(await screen.findByRole("button", { name: /shop-api/ }));

    const panel = await screen.findByRole("complementary", { name: "Resource details" });
    expect(await within(panel).findByText("HTTP 200")).toBeDefined();
    expect(within(panel).getByText("connects to")).toBeDefined();
    expect(within(panel).getByRole("button", { name: /postgres/ })).toBeDefined();
  });

  it("renders untrusted attribute values as text, not HTML", async () => {
    renderConsole();
    fireEvent.click(await screen.findByRole("button", { name: /shop-api/ }));

    const panel = await screen.findByRole("complementary", { name: "Resource details" });
    expect(await within(panel).findByText("<img src=x onerror=alert(1)>")).toBeDefined();
    expect(panel.querySelector("img")).toBeNull();
  });

  it("closes the details with Escape and returns focus to the list", async () => {
    renderConsole();
    const item = await screen.findByRole("button", { name: /shop-api/ });
    fireEvent.click(item);
    await screen.findByRole("complementary", { name: "Resource details" });

    fireEvent.keyDown(window, { key: "Escape" });

    expect(details()).toBeNull();
    expect(document.activeElement).toBe(item);
  });

  it("warns when the topology is truncated", async () => {
    topology = { ...baseTopology, truncated: true };
    renderConsole();

    expect((await screen.findByRole("alert")).textContent).toContain("display limit");
  });

  it("drops the selection when the resource disappears", async () => {
    const client = renderConsole();
    fireEvent.click(await screen.findByRole("button", { name: /shop-api/ }));
    await screen.findByRole("complementary", { name: "Resource details" });

    act(() => {
      client.setQueryData(["topology"], { ...baseTopology, resources: [db, grafana] });
    });
    await waitFor(() => {
      expect(details()).toBeNull();
    });

    act(() => {
      client.setQueryData(["topology"], baseTopology);
    });
    expect(await screen.findByRole("button", { name: /shop-api/ })).toBeDefined();
    expect(details()).toBeNull();
  });
});
