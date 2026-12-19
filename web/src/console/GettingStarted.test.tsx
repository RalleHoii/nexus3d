import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Source } from "../api/client";
import { signedIn } from "../test/session";
import { GettingStarted } from "./GettingStarted";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

const demo: Source = { id: "s1", name: "demo", kind: "mock", capabilities: [], last_sync_at: null, last_sync_error: null, resource_count: 1, managed_by: "server" };

function stub(channels: unknown[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url === "/api/v1/alerts/channels") return Promise.resolve(Response.json(channels));
      if (url === "/api/v1/backups") return Promise.resolve(Response.json({ available: true, interval_hours: 24 }));
      if (url === "/api/v1/settings") return Promise.resolve(Response.json({ demo: { enabled: true } }));
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
}

function show(sources: Source[]) {
  const onAdd = vi.fn();
  const onSettings = vi.fn();
  render(
    <QueryClientProvider client={signedIn("admin")}>
      <GettingStarted sources={sources} onAdd={onAdd} onSettings={onSettings} />
    </QueryClientProvider>,
  );
  return { onAdd, onSettings };
}

it("lists what is left and leads to it", async () => {
  stub([]);
  const { onAdd, onSettings } = show([demo]);
  const card = await screen.findByRole("region", { name: "Getting started" });
  expect(within(card).getByText(/1 of 4/)).toBeDefined(); // copies are kept already
  fireEvent.click(within(card).getByRole("button", { name: "Add something" }));
  expect(onAdd).toHaveBeenCalled();
  fireEvent.click(within(card).getByRole("button", { name: "Set up alerts" }));
  expect(onSettings).toHaveBeenCalledWith("Alerts");
  fireEvent.click(within(card).getByRole("button", { name: "Hide" }));
  expect(screen.queryByRole("region", { name: "Getting started" })).toBeNull();
  expect(window.localStorage.getItem("nexus3d.getting-started")).toBe("hidden");
});

it("counts own sources and channels as done", async () => {
  stub([{ id: "c1" }]);
  show([demo, { ...demo, id: "s2", name: "nas", kind: "proxmox", resource_count: 1, managed_by: "console" }]);
  const card = await screen.findByRole("region", { name: "Getting started" });
  expect(within(card).getByText(/3 of 4/)).toBeDefined();
  expect(within(card).getAllByRole("button").map((b) => b.textContent)).toEqual(["Hide", "Turn off demo"]);
});
