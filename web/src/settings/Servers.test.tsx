import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Server } from "../api/client";
import { signedIn } from "../test/session";
import { isLoopback, joinCommands } from "./servers";
import { ServersPanel } from "./ServersPanel";

const waiting: Server = {
  name: "pve-01",
  zone: "lab",
  state: "waiting",
  fixed: false,
  version: null,
  enrolled_at: null,
  last_seen_at: null,
  token_expires_at: "2026-01-15T13:00:00Z",
  containers: 0,
  discovery: { enabled: true, state: "disconnected", devices: 0, reported_at: null, excluded: [] },
};

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let servers: Server[];
let address: { url: string | null; pinned: boolean };

beforeEach(() => {
  calls = [];
  servers = [];
  address = { url: null, pinned: false };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      const json = (value: unknown, status = 200) => Promise.resolve(Response.json(value, { status }));
      if (url === "/api/v1/agents" && method === "GET") return json(servers);
      if (url === "/api/v1/agents/address" && method === "GET") return json(address);
      if (url === "/api/v1/agents/address" && method === "PUT") {
        address = { url: (body as { url: string | null }).url, pinned: false };
        return json(address);
      }
      if (url === "/api/v1/agents" && method === "POST") {
        servers = [waiting];
        return json({ server: waiting, token: "tok-123" }, 201);
      }
      if (url === "/api/v1/agents/pve-01/token") return json({ server: waiting, token: "tok-456" });
      if (url === "/api/v1/agents/pve-01/revoke") return json({ ...waiting, state: "revoked" });
      if (url === "/api/v1/agents/pve-01/discovery") return json(servers[0]);
      return json({}, 404);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show() {
  render(
    <QueryClientProvider client={signedIn("admin")}>
      <ServersPanel />
    </QueryClientProvider>,
  );
}

describe("servers with an agent (M7b)", () => {
  it("adds a server and shows how to start its agent, then waits for it", async () => {
    show();
    expect(await screen.findByText("No servers yet.")).toBeDefined();
    fireEvent.change(screen.getByLabelText("Server name"), { target: { value: "pve-01" } });
    fireEvent.change(screen.getByLabelText("Zone (optional)"), { target: { value: "lab" } });
    fireEvent.click(screen.getByRole("button", { name: "Add server" }));

    const join = await screen.findByRole("region", { name: "Join pve-01" });
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "pve-01", zone: "lab" });
    const snippet = within(join).getByText(/docker run -d/).textContent;
    expect(snippet).toContain("NEXUS3D_JOIN_TOKEN=tok-123");
    expect(snippet).toContain("--read-only --cap-drop ALL");
    expect(snippet).toContain("/var/run/docker.sock:/var/run/docker.sock:ro");
    expect(snippet).toContain("--network host");
    // Without device discovery: the container's own network.
    fireEvent.click(within(join).getByLabelText(/Find the devices on this server's network/));
    expect(within(join).getByText(/docker run -d/).textContent).not.toContain("--network host");
    expect(within(join).getByRole("status").textContent).toBe("Waiting for the agent…");

    servers = [{ ...waiting, state: "connected", containers: 14, token_expires_at: null }];
    await waitFor(
      () => {
        expect(within(join).getByRole("status").textContent).toBe("Connected: 14 containers found");
      },
      { timeout: 4000 },
    );
  });

  it("shows how a server in another network reaches the console (ADR 0036)", async () => {
    show();
    await screen.findByText("No servers yet.");
    fireEvent.change(screen.getByLabelText("Server name"), { target: { value: "pve-01" } });
    fireEvent.click(screen.getByRole("button", { name: "Add server" }));
    const join = await screen.findByRole("region", { name: "Join pve-01" });
    expect(within(join).getByText(/docker run -d/).textContent).toContain(`NEXUS3D_URL=${window.location.origin}`);

    fireEvent.click(within(join).getByRole("button", { name: "In another network" }));
    expect(within(join).getByText(/--profile tailscale up -d/)).toBeDefined();
    expect(within(join).queryByText(/docker run -d/)).toBeNull(); // no address yet
    fireEvent.change(within(join).getByLabelText("Address servers reach the console at"), {
      target: { value: "https://nexus3d.tail0123.ts.net" },
    });
    fireEvent.click(within(join).getByRole("button", { name: "Save address" }));
    await waitFor(() => {
      expect(within(join).getByText(/docker run -d/).textContent).toContain("NEXUS3D_URL=https://nexus3d.tail0123.ts.net \\");
    });
    expect(calls.find((c) => c.url === "/api/v1/agents/address" && c.method === "PUT")?.body).toEqual({
      url: "https://nexus3d.tail0123.ts.net",
    });
    expect(within(join).getByText(/docker run -d/).textContent).not.toContain("NEXUS3D_AGENT_INSECURE");
  });

  it("starts with the other network when an address is saved, and shows a fixed one", async () => {
    address = { url: "https://agents.nexus.example", pinned: true };
    servers = [waiting];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "New join token" }));
    const join = await screen.findByRole("region", { name: "Join pve-01" });
    expect(await within(join).findByText(/NEXUS3D_URL=https:\/\/agents\.nexus\.example/)).toBeDefined();
    expect(within(join).getByText("Set by NEXUS3D_AGENT_URL.")).toBeDefined();
    expect(within(join).queryByRole("button", { name: "Save address" })).toBeNull();
  });

  it("refuses a name the server would refuse", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Server name"), { target: { value: "PVE 01" } });
    expect(screen.getByRole("button", { name: "Add server" })).toHaveProperty("disabled", true);
    expect(screen.getByText(/Lower-case letters, digits and dashes/)).toBeDefined();
  });

  it("asks before revoking", async () => {
    servers = [{ ...waiting, state: "connected", containers: 3, version: "0.1.0", token_expires_at: null }];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Revoke" }));
    const confirm = screen.getByRole("alertdialog", { name: "Revoke pve-01" });
    expect(calls.some((c) => c.url.endsWith("/revoke"))).toBe(false);
    fireEvent.click(within(confirm).getByRole("button", { name: "Revoke" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/agents/pve-01/revoke" && c.method === "POST")).toBe(true);
    });
  });
});

describe("the join commands", () => {
  it("carry the console's address and the token, and only read the socket", () => {
    const { run, compose } = joinCommands("https://nexus3d.example.org", "tok");
    for (const text of [run, compose]) {
      expect(text).toContain("https://nexus3d.example.org");
      expect(text).toContain("tok");
      expect(text).toContain("/var/run/docker.sock:/var/run/docker.sock:ro");
    }
    expect(run).not.toContain("--privileged");
    expect(run).toMatch(/ghcr\.io\/rallehoii\/nexus3d-agent:latest$/);
    expect(compose).toContain("image: ghcr.io/rallehoii/nexus3d-agent:latest");
    expect(run).not.toContain("INSECURE");
  });

  it("allow plain HTTP only for a console on http://", () => {
    const { run, compose } = joinCommands("http://192.0.2.10:8000", "tok");
    expect(run).toContain("-e NEXUS3D_AGENT_INSECURE=1 \\");
    expect(compose).toContain('NEXUS3D_AGENT_INSECURE: "1"');
  });

  it("join the host's network only for discovery", () => {
    expect(joinCommands("https://nexus3d.example.org", "tok").compose).toContain("network_mode: host");
    const plain = joinCommands("https://nexus3d.example.org", "tok", { lan: false });
    expect(plain.run).not.toContain("--network");
    expect(plain.compose).not.toContain("network_mode");
  });
});

describe("devices around a server (ADR 0027)", () => {
  const connected: Server = { ...waiting, state: "connected", containers: 3, token_expires_at: null };

  it("says what discovery sees, and why it sees nothing", async () => {
    servers = [
      { ...connected, discovery: { ...connected.discovery, state: "active", devices: 7 } },
      { ...connected, name: "nas-01", discovery: { ...connected.discovery, state: "container_only" } },
      { ...connected, name: "old-01", discovery: { ...connected.discovery, state: "unsupported", devices: 2 } },
      { ...connected, name: "nas-02", discovery: { ...connected.discovery, state: "failing", devices: 3 } },
    ];
    show();
    expect(await screen.findByText("7 devices found on its network.")).toBeDefined();
    expect(screen.getByText(/sees only its container network\. Start it with --network host/)).toBeDefined();
    expect(screen.getByText(/does not offer device discovery.* 2 devices found before stay for a day\./)).toBeDefined();
    expect(screen.getByText(/The last look for devices failed/)).toBeDefined();
  });

  it("turns discovery off and includes an excluded device again", async () => {
    const excluded = [
      { mac: "02:00:00:00:00:01", name: "router.example.org" },
      { mac: "02:00:00:00:00:20", name: null },
    ];
    servers = [{ ...connected, discovery: { ...connected.discovery, state: "active", devices: 2, excluded } }];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Turn discovery off" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ enabled: false });
    });
    const list = screen.getByRole("list", { name: "Excluded on pve-01" });
    expect(within(list).getByText("router.example.org")).toBeDefined();
    fireEvent.click(within(list).getAllByRole("button", { name: "Include again" })[0] as HTMLElement);
    await waitFor(() => {
      expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ include: ["02:00:00:00:00:01"] });
    });
  });

  it("leaves a server from nexus.yaml to be changed there", async () => {
    servers = [{ ...connected, fixed: true, discovery: { ...connected.discovery, state: "active", devices: 1 } }];
    show();
    expect(await screen.findByText("1 device found on its network.")).toBeDefined();
    expect(screen.queryByRole("button", { name: /Turn discovery/ })).toBeNull();
  });
});


describe("the address in the join commands", () => {
  it("knows the addresses that mean this machine", () => {
    for (const h of ["localhost", "LOCALHOST", "app.localhost", "127.0.0.1", "127.1.2.3", "::1", "[::1]"]) {
      expect(isLoopback(h), h).toBe(true);
    }
    for (const h of ["192.0.2.10", "nexus3d.example.org", "localhost.example.org", "1270.0.0.1"]) {
      expect(isLoopback(h), h).toBe(false);
    }
  });
});
