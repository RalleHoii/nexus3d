import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings } from "../api/client";
import { signedIn } from "../test/session";
import { ProxmoxPanel } from "./ProxmoxPanel";

const settings: ConsoleSettings = {
  demo: { enabled: true, pinned: false },
  sources: [{ kind: "docker", name: "docker", url: "http://socket-proxy:2375", zone: null, merged: true }],
  file_sources: [],
  assistant: {
    provider: "none",
    model: null,
    base_url: null,
    effort: "high",
    preset: null,
    require_zdr: false,
    api_key_set: false,
    pinned: false,
    active: false,
  },
  shadowed_sources: [],
  proxy: { behind_proxy: false, pinned: false, detected: false },
  onboarding_done: true,
  revision: "r1",
  require_2fa_admins: false,
  require_2fa_pinned: false,
  ai: { enabled: true, pinned: false },
  appearance: { theme_default: null },
  tokens: [],
};

let calls: { url: string; body: unknown }[];

beforeEach(() => {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      return Promise.resolve(Response.json(url.startsWith("/api/v1/sources") ? [] : settings));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ProxmoxPanel", () => {
  it("saves the host, keeps the other sources, then sends the secret once", async () => {
    render(
      <QueryClientProvider client={signedIn()}>
        <ProxmoxPanel settings={settings} submitLabel="Save" />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "+ Add Proxmox host" }));
    fireEvent.change(screen.getByLabelText("API address"), { target: { value: "https://pve.example:8006" } });
    fireEvent.change(screen.getByLabelText("Token ID"), { target: { value: "nexus@pve!read" } });
    fireEvent.change(screen.getByLabelText("Token secret"), { target: { value: "secret-for-tests" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/sources/pve/token")).toBe(true);
    });
    const sources = calls.find((c) => c.url === "/api/v1/settings/sources")?.body as { sources: { kind: string }[] };
    expect(sources.sources.map((s) => s.kind)).toEqual(["docker", "proxmox"]);
    expect(calls.find((c) => c.url === "/api/v1/settings/sources/pve/token")?.body).toEqual({ secret: "secret-for-tests" });
    // The secret is not kept in the form.
    expect(screen.getByLabelText<HTMLInputElement>("Token secret").value).toBe("");
  });

  it("says when a secret is stored, without showing it", () => {
    render(
      <QueryClientProvider client={signedIn()}>
        <ProxmoxPanel
          settings={{
            ...settings,
            sources: [{ kind: "proxmox", name: "pve", url: "https://pve.example:8006", token_id: "nexus@pve!read", ca: null, zone: null }],
            tokens: ["pve"],
          }}
          submitLabel="Save"
        />
      </QueryClientProvider>,
    );
    expect(screen.getByLabelText("Token secret (stored; enter to replace)")).toBeDefined();
  });

  it("puts a host's nodes, VMs and containers in a zone: its name until one is chosen", async () => {
    render(
      <QueryClientProvider client={signedIn()}>
        <ProxmoxPanel settings={settings} submitLabel="Save" />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "+ Add Proxmox host" }));
    expect(screen.getByLabelText<HTMLInputElement>("Zone").value).toBe("pve");
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Home PVE" } });
    expect(screen.getByLabelText<HTMLInputElement>("Zone").value).toBe("home-pve");
    fireEvent.change(screen.getByLabelText("Zone"), { target: { value: "basement" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "pve-01" } });
    expect(screen.getByLabelText<HTMLInputElement>("Zone").value).toBe("basement"); // chosen: kept
    fireEvent.change(screen.getByLabelText("API address"), { target: { value: "https://pve.example:8006" } });
    fireEvent.change(screen.getByLabelText("Token ID"), { target: { value: "nexus@pve!read" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/sources")).toBe(true);
    });
    const saved = calls.find((c) => c.url === "/api/v1/settings/sources")?.body as {
      sources: { kind: string; name: string; zone: string | null }[];
    };
    expect(saved.sources.find((s) => s.kind === "proxmox")).toMatchObject({ name: "pve-01", zone: "basement" });
  });
});
