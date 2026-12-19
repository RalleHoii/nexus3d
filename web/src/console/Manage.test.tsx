import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings, Resource, Source, Topology } from "../api/client";
import { parseAddress } from "../manage/address";
import { managedOf } from "../manage/managed";
import { score } from "../manage/score";
import { Console } from "./Console";
import { signedIn } from "../test/session";

// Changing resources from the views (M7c): menus, Add, Undo, palette and keys.

function resource(id: string, name: string, source: string, overrides: Partial<Resource> = {}): Resource {
  return {
    id,
    source_id: source,
    external_id: name,
    type: "device",
    name,
    zone: "home",
    attributes: {},
    status: "unknown",
    stale: false,
    simulated: false,
    flapping: false, unconfirmed: false,
    last_seen_at: "2026-01-15T12:00:00Z",
    ...overrides,
  };
}

const source = (id: string, name: string, kind: string, managed_by: Source["managed_by"]): Source => ({
  id,
  name,
  kind,
  capabilities: [],
  last_sync_at: "2026-01-15T12:00:00Z",
  last_sync_error: null,
  resource_count: 1,
  managed_by,
});

const SOURCES: Source[] = [
  source("s-demo", "demo", "mock", "server"),
  source("s-inv", "inventory", "manual", "console"),
  source("s-web", "websites", "probe", "console"),
  source("s-file", "office", "manual", "file"),
  source("s-dock", "nas-docker", "docker", "console"),
];

const router = resource("r1", "router", "s-inv");
const nas = resource("r2", "nas", "s-inv", { type: "host", status: "healthy" });
const postgres = resource("r3", "postgres", "s-demo", { type: "database", status: "healthy" });
const shop = resource("r4", "shop.example", "s-web", { type: "website", external_id: "site:shop.example" });

const settings: ConsoleSettings = {
  demo: { enabled: true, pinned: false },
  sources: [
    { kind: "manual", confirm_after: 2, name: "inventory", zone: null, resources: [{ name: "router", type: "device" }, { name: "nas", type: "host", depends_on: ["router"] }] },
    { kind: "probe", confirm_after: 2, name: "websites", zone: "websites", endpoints: [{ name: "shop.example", url: "https://shop.example/" }] },
  ],
  file_sources: [],
  shadowed_sources: [],
  assistant: { provider: "none", model: null, base_url: null, effort: "high", preset: null, require_zdr: false, api_key_set: false, pinned: false, active: false },
  proxy: { behind_proxy: false, pinned: false, detected: false },
  onboarding_done: true,
  revision: "r1",
  require_2fa_admins: false,
  require_2fa_pinned: false,
  ai: { enabled: true, pinned: false },
  appearance: { theme_default: null },
};

type Call = { url: string; method: string; body: unknown };
let calls: Call[] = [];
let topology: Topology;
let restoreDrops: string[] = [];

beforeEach(() => {
  calls = [];
  restoreDrops = [];
  topology = { generated_at: "", resources: [router, nas, postgres, shop], relations: [], truncated: false };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      const json = (value: unknown, status = 200) => Promise.resolve(Response.json(value, { status }));
      if (url === "/api/v1/topology") return json(topology);
      if (url === "/api/v1/sources") return json(SOURCES);
      if (url === "/api/v1/settings") return json(settings);
      if (url === "/api/v1/diagnoses/assistant") return json({ enabled: false, provider: "none", model: null, endpoint: null, sends: [] });
      if (url === "/api/v1/inventory/manual/inventory/router" && method === "DELETE") {
        return json({ source: "inventory", index: 0, resource: { name: "router", type: "device" }, dependents: [{ source: "inventory", name: "nas", ref: "router" }] });
      }
      if (url === "/api/v1/inventory/manual/restore") return json({ source: "inventory", resource: { name: "router", type: "device" }, dropped: restoreDrops });
      if (url === "/api/v1/inventory/manual/inventory/nas" && method === "DELETE") {
        return json({ source: "inventory", index: 1, resource: { name: "nas", type: "host" }, dependents: [] });
      }
      if (url === "/api/v1/inventory/manual" && method === "POST") return json({ source: "inventory", resource: body && (body as { resource: unknown }).resource }, 201);
      if (url === "/api/v1/inventory/websites" && method === "POST") {
        return json({ source: "websites", endpoint: { name: "status.example", url: (body as { url: string }).url } }, 201);
      }
      if (url.startsWith("/api/v1/resources/") && url.endsWith("/checks")) return json([]);
      if (url.startsWith("/api/v1/resources/")) {
        const id = url.split("/").pop() ?? "";
        const r = topology.resources.find((x) => x.id === id);
        return json({ ...r, signals: [], relations_out: [], relations_in: [] });
      }
      if (url.startsWith("/api/v1/diagnoses?")) return json([]);
      if (url === "/api/v1/incidents?state=open") return json([]);
      if (url === "/api/v1/events?limit=100") return json({ items: [], next_cursor: null });
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderConsole() {
  const client = signedIn();
  render(
    <QueryClientProvider client={client}>
      <Console />
    </QueryClientProvider>,
  );
}

/** A resource's row in the list (not its "⋯" button). */
async function row(name: string): Promise<HTMLElement> {
  const list = await screen.findByRole("table", { name: "Resources" });
  const found = within(list)
    .getAllByRole("button")
    .find((b) => b.hasAttribute("data-resource-id") && b.textContent === name);
  if (!found) throw new Error(`no row ${name}`);
  return found;
}

function noRow(name: string): boolean {
  return ![...document.querySelectorAll("[data-resource-id]")].some((s) => s.textContent === name);
}

describe("rules", () => {
  it("tell what the console can change, and why not", () => {
    const [demo, inventory, websites, office, docker] = SOURCES;
    expect(managedOf(router, inventory).handle).toEqual({ kind: "manual", source: "inventory", name: "router" });
    expect(managedOf(shop, websites).handle).toEqual({ kind: "website", source: "websites", name: "shop.example" });
    expect(managedOf(resource("x", "shop.example", "s-web", { external_id: "dns:shop.example" }), websites).reason).toMatch(/Follows from a website/);
    expect(managedOf(postgres, demo).reason).toMatch(/Part of the demo/);
    expect(managedOf(router, office).reason).toMatch(/nexus.yaml/);
    expect(managedOf(router, docker).reason).toMatch(/Discovered by Docker/);
    expect(managedOf(router, undefined).reason).toMatch(/not known/);
  });

  it("read an address as a URL or host and port", () => {
    expect(parseAddress("")).toEqual({ check: null });
    expect(parseAddress(" https://nas.example/ ")).toEqual({ check: { kind: "http", url: "https://nas.example/" } });
    expect(parseAddress("192.0.2.1:22")).toEqual({ check: { kind: "tcp", host: "192.0.2.1", port: 22 } });
    expect(parseAddress("[2001:db8::1]:443")).toEqual({ check: { kind: "tcp", host: "2001:db8::1", port: 443 } });
    expect(parseAddress("nas.example")).toHaveProperty("error");
    expect(parseAddress("nas.example:70000")).toHaveProperty("error");
  });

  it("rank prefix matches over word and letter matches", () => {
    const prefix = score("postgres", "post") ?? 0;
    const word = score("Add website", "web") ?? 0;
    const letters = score("prometheus", "pms") ?? 0;
    expect(prefix).toBeGreaterThan(word);
    expect(word).toBeGreaterThan(letters);
    expect(score("redis", "xyz")).toBeNull();
  });
});

describe("context menu", () => {
  it("deletes at once and brings the resource back with Undo", async () => {
    renderConsole();
    fireEvent.contextMenu(await row("router"), { clientX: 40, clientY: 200 });

    const menu = screen.getByRole("menu", { name: "Actions for router" });
    await waitFor(() => {
      expect(document.activeElement).toBe(within(menu).getByRole("menuitem", { name: "Investigate" }));
    });
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Delete" }));

    await waitFor(() => {
      expect(noRow("router")).toBe(true);
    });
    const toast = await screen.findByText(/Deleted router and 1 dependency on it/);
    expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/v1/inventory/manual/inventory/router")).toBe(true);
    fireEvent.click(within(toast.closest("li") as HTMLElement).getByRole("button", { name: /Undo/ }));
    expect(await row("router")).toBeDefined();
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/inventory/manual/restore")?.body).toMatchObject({ source: "inventory", index: 0 });
    });
  });

  it("is driven by the keyboard and shows why actions are unavailable", async () => {
    renderConsole();
    const item = await row("postgres");
    item.focus();
    fireEvent.contextMenu(item);

    const menu = screen.getByRole("menu", { name: "Actions for postgres" });
    const deleteItem = within(menu).getByRole("menuitem", { name: "Delete" });
    expect(deleteItem.getAttribute("aria-disabled")).toBe("true");
    expect(within(menu).getByText(/Part of the demo/)).toBeDefined();
    fireEvent.click(deleteItem);
    expect(screen.getByRole("menu")).toBeDefined(); // nothing happens, the menu stays
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    await waitFor(() => {
      expect(document.activeElement?.textContent).toContain("What if this fails?");
    });
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    await waitFor(() => {
      expect(document.activeElement?.textContent).toContain("Edit");
    });
    // The first letter moves to the next entry with it: "Connect…" (unavailable, still
    // reachable with its reason), then "Copy name".
    fireEvent.keyDown(menu, { key: "c" });
    await waitFor(() => {
      expect(document.activeElement?.textContent).toContain("Connect");
    });
    fireEvent.keyDown(menu, { key: "c" });
    await waitFor(() => {
      expect(document.activeElement?.textContent).toContain("Copy name");
    });
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(item);
  });
});

describe("adding", () => {
  it("adds a website from the header and selects it once it appears", async () => {
    renderConsole();
    fireEvent.click(await screen.findByRole("button", { name: "Add" }));
    const dialog = screen.getByRole("dialog", { name: "Add" });
    expect(document.activeElement).toBe(within(dialog).getByLabelText("URL"));
    fireEvent.change(within(dialog).getByLabelText("URL"), { target: { value: "https://status.example/" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add website" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Add" })).toBeNull();
    });
    expect(calls.find((c) => c.url === "/api/v1/inventory/websites")?.body).toEqual({ url: "https://status.example/" });
  });

  it("adds a device with the zone of the place it was asked for, after N", async () => {
    renderConsole();
    await row("router");
    fireEvent.keyDown(window, { key: "n" });
    const dialog = screen.getByRole("dialog", { name: "Add" });
    fireEvent.click(within(dialog).getByRole("tab", { name: /Device or service/ }));
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "switch" } });
    fireEvent.change(within(dialog).getByLabelText("Address"), { target: { value: "192.0.2.2:22" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add" }));

    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/inventory/manual")?.body).toEqual({
        resource: { name: "switch", type: "device", zone: null, attributes: {}, check: { kind: "tcp", host: "192.0.2.2", port: 22 }, depends_on: [] },
      });
    });
  });
});

describe("keys and palette", () => {
  it("leaves typing alone and opens the palette with Ctrl+K", async () => {
    renderConsole();
    await row("router");
    const search = screen.getByRole("searchbox", { name: "Search resources" });
    search.focus();
    fireEvent.keyDown(search, { key: "n" });
    expect(screen.queryByRole("dialog", { name: "Add" })).toBeNull();

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const palette = screen.getByRole("dialog", { name: "Command palette" });
    const input = within(palette).getByRole("combobox");
    fireEvent.change(input, { target: { value: "nas" } });
    expect(within(palette).getByRole("option", { name: /nas/ }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(input, { key: "Enter" });

    const details = await screen.findByRole("complementary", { name: "Resource details" });
    expect(await within(details).findByRole("heading", { name: "nas" })).toBeDefined();
  });

  it("edits the selected resource with E, in the panel", async () => {
    renderConsole();
    fireEvent.click(await row("nas"));
    await screen.findByRole("toolbar", { name: "Resource actions" });
    fireEvent.keyDown(window, { key: "e" });

    const form = await screen.findByRole("form", { name: "Edit nas" });
    expect(within(form).getByLabelText<HTMLInputElement>("Name").value).toBe("nas");
    expect(within(within(form).getByRole("list", { name: "Dependencies" })).getByText("router")).toBeDefined(); // its dependency
  });
});

describe("review findings", () => {
  it("sends a name with slashes as one segment, so the browser cannot resolve '..'", async () => {
    const { api } = await import("../api/client");
    await api.deleteWebsite("websites", "shop.example/a/../b").catch(() => undefined);
    expect(calls.at(-1)?.url).toBe("/api/v1/inventory/websites/websites/shop.example%2Fa%2F..%2Fb");
  });

  it("deletes the focused row with Del, not the selected one", async () => {
    renderConsole();
    fireEvent.click(await row("router"));
    const nas = await row("nas");
    nas.focus();
    fireEvent.keyDown(nas, { key: "Delete" });

    await waitFor(() => {
      expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/inventory/nas"))).toBe(true);
    });
    expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/inventory/router"))).toBe(false);
  });

  it("opens no palette over another dialog", async () => {
    renderConsole();
    await row("router");
    fireEvent.keyDown(window, { key: "n" });
    fireEvent.keyDown(document.activeElement ?? window, { key: "k", ctrlKey: true });

    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("says when Undo could not restore a dependency that is gone", async () => {
    restoreDrops = ["switch"];
    renderConsole();
    fireEvent.contextMenu(await row("router"), { clientX: 40, clientY: 200 });
    fireEvent.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Delete" }));
    const toast = await screen.findByText(/Deleted router/);
    fireEvent.click(within(toast.closest("li") as HTMLElement).getByRole("button", { name: /Undo/ }));

    expect(await screen.findByText("Restored router, without its dependency on switch: deleted in the meantime")).toBeDefined();
  });

  it("shows in the palette what cannot be done, with the reason", async () => {
    renderConsole();
    fireEvent.click(await row("postgres"));
    await screen.findByRole("complementary", { name: "Resource details" });
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "delete" } });

    const option = screen.getByRole("option", { name: /Delete postgres/ });
    expect(option.getAttribute("aria-disabled")).toBe("true");
    expect(option.textContent).toMatch(/Part of the demo/);
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Enter" });
    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeDefined(); // nothing ran
  });
});
