import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { ConsoleSettings, Resource, Source } from "../api/client";
import { signedIn } from "../test/session";
import { guests, suggestedGuest } from "./guests";
import { DockerPanel } from "./panels";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const source = (id: string, name: string, kind: string): Source => ({
  id, name, kind, capabilities: [], last_sync_at: null, last_sync_error: null, resource_count: 1, managed_by: "console",
});
const resource = (id: string, src: string, type: Resource["type"], name: string, external: string): Resource => ({
  id, source_id: src, external_id: external, type, name, zone: null, attributes: {}, status: "healthy",
  stale: false, simulated: false, flapping: false, unconfirmed: false, last_seen_at: "2026-10-31T00:00:00Z",
});

const SOURCES = [source("s-pve", "pve", "proxmox"), source("s-d1", "docker-mgmt01", "docker"), source("s-d2", "docker-nexus01", "docker")];
const RESOURCES = [
  resource("n", "s-pve", "host", "srv01", "node/srv01"),
  resource("l", "s-pve", "container", "mgmt01", "lxc/100"),
  resource("v", "s-pve", "vm", "nexus01", "qemu/101"),
  resource("h1", "s-d1", "host", "mgmt01", "host"),
  resource("c1", "s-d1", "container", "sonarr", "container:sonarr"),
  resource("h2", "s-d2", "host", "nexus01", "host"),
];

it("offers the nodes, VMs and LXCs of other sources, never Docker's own containers", () => {
  const found = guests(RESOURCES, SOURCES, "docker-mgmt01");
  expect(found.map((g) => g.label)).toEqual(["mgmt01 (LXC · pve)", "nexus01 (VM · pve)", "srv01 (Host · pve)"]);
  expect(found.find((g) => g.name === "mgmt01")?.ref).toBe("pve/lxc/100");
});

it("proposes the guest named like the host Docker reports, only when it is one", () => {
  const candidates = guests(RESOURCES, SOURCES, "docker-mgmt01");
  expect(suggestedGuest(RESOURCES, SOURCES, "docker-mgmt01", candidates)?.ref).toBe("pve/lxc/100");
  const twice = [...RESOURCES, resource("l2", "s-pve", "vm", "mgmt01", "qemu/200")];
  expect(suggestedGuest(twice, SOURCES, "docker-mgmt01", guests(twice, SOURCES, "docker-mgmt01"))).toBeNull();
});

it("asks before it links a Docker host to its guest, then saves runs_on", async () => {
  const posted: unknown[] = [];
  const settings = {
    sources: [{ kind: "docker", name: "docker-mgmt01", url: "http://192.0.2.31:2375", zone: null, runs_on: null, merged: true }],
    revision: "r1", tokens: [], shadowed_sources: [], file_sources: [],
  } as unknown as ConsoleSettings;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/topology") return Promise.resolve(Response.json({ generated_at: "", resources: RESOURCES, relations: [], truncated: false }));
      if (url === "/api/v1/sources") return Promise.resolve(Response.json(SOURCES));
      if (init?.method === "PUT") posted.push(JSON.parse(init.body as string));
      return Promise.resolve(Response.json(settings));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <DockerPanel settings={settings} submitLabel="Save" />
    </QueryClientProvider>,
  );
  const yes = await screen.findByRole("button", { name: "Yes, it runs on mgmt01" });
  expect(screen.getByText(/Is it mgmt01 \(LXC · pve\)\?/)).toBeDefined();
  expect(screen.getByLabelText<HTMLSelectElement>("Runs on (optional)").value).toBe(""); // nothing linked yet
  fireEvent.click(yes);
  expect(screen.getByLabelText<HTMLSelectElement>("Runs on (optional)").value).toBe("pve/lxc/100");
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => {
    expect(posted).toHaveLength(1);
  });
  const saved = (posted[0] as { sources: { runs_on: string; merged: boolean }[] }).sources[0];
  expect(saved?.runs_on).toBe("pve/lxc/100");
  expect(saved?.merged).toBe(true); // one resource with its guest by default (homelab test 2026-11-03)
  // It can be kept apart again.
  fireEvent.click(screen.getByLabelText(/One resource with it/));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => {
    expect(posted).toHaveLength(2);
  });
  expect((posted[1] as { sources: { merged: boolean }[] }).sources[0]?.merged).toBe(false);
});
