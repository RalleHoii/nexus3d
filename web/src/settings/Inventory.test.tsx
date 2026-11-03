import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings, ImportPreview, ManualResource } from "../api/client";
import { BackupPanel } from "./BackupPanel";
import { parseCsv } from "./csv";
import { InventoryPanel } from "./InventoryPanel";
import { signedIn } from "../test/session";

const base: ConsoleSettings = {
  demo: { enabled: true, pinned: false },
  sources: [],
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

function stub(routes: Record<string, (body: unknown) => unknown> = {}) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method: init?.method ?? "GET", body });
      const route = routes[url];
      if (route) return Promise.resolve(Response.json(route(body)));
      if (url === "/api/v1/sources") {
        return Promise.resolve(Response.json([{ id: "s1", name: "demo", kind: "mock", capabilities: [], last_sync_at: null, last_sync_error: null, managed_by: "server" }]));
      }
      if (url === "/api/v1/topology") {
        return Promise.resolve(
          Response.json({
            generated_at: "",
            resources: [{ id: "r1", source_id: "s1", external_id: "postgres", type: "database", name: "postgres", zone: "home", attributes: {}, status: "healthy", stale: false, simulated: false, flapping: false, unconfirmed: false, last_seen_at: "" }],
            relations: [],
            truncated: false,
          }),
        );
      }
      return Promise.resolve(Response.json(base));
    }),
  );
  return calls;
}

function renderPanel(node: React.ReactNode) {
  const client = signedIn();
  render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("CSV lines", () => {
  it("become resources with checks, and errors name the line", () => {
    const { rows, errors } = parseCsv(
      "name,type,zone,check\nrouter,device,home,tcp:192.0.2.1:443\nnas,host,,http:https://nas.example/\nfridge,toaster,,\nswitch,device,home,ping",
    );

    expect(rows).toEqual([
      { name: "router", type: "device", zone: "home", check: { kind: "tcp", host: "192.0.2.1", port: 443 } },
      { name: "nas", type: "host", zone: null, check: { kind: "http", url: "https://nas.example/" } },
    ]);
    expect(errors).toEqual([
      'line 4: unknown type "toaster"',
      "line 5: write the check as tcp:host:port or http:URL",
    ]);
  });
});

describe("CSV checks", () => {
  it("read IPv6, plain URLs and ports, and refuse what would be misread", () => {
    const { rows, errors } = parseCsv(
      [
        "name,type,zone,check",
        "a,device,,tcp:[2001:db8::1]:443",
        "b,device,,tcp:2001:db8::2:22",
        "c,host,,http://192.0.2.1/",
        "d,host,,https://nas.example/",
        "name,device,,",
        "e,device,,tcp:h:443:999",
        "f,device,,tcp:192.0.2.1:99999",
        "a,device,,",
      ].join("\n"),
    );

    expect(rows.map((r) => [r.name, r.check])).toEqual([
      ["a", { kind: "tcp", host: "2001:db8::1", port: 443 }],
      ["b", { kind: "tcp", host: "2001:db8::2", port: 22 }],
      ["c", { kind: "http", url: "http://192.0.2.1/" }],
      ["d", { kind: "http", url: "https://nas.example/" }],
      ["name", undefined], // only the first line can be the header
    ]);
    expect(errors).toEqual([
      "line 7: write the check as tcp:host:port or http:URL",
      "line 8: write the check as tcp:host:port or http:URL",
      'line 9: "a" appears twice',
    ]);
  });
});

describe("inventory", () => {
  it("adds a device with a check and a dependency, then saves it as a manual source", async () => {
    const calls = stub();
    renderPanel(<InventoryPanel settings={base} submitLabel="Save" />);

    fireEvent.click(screen.getByRole("button", { name: "+ Add resource" }));
    const editor = screen.getByRole("form", { name: "Resource" });
    fireEvent.change(within(editor).getByLabelText("Name"), { target: { value: "router" } });
    fireEvent.change(within(editor).getByLabelText("Address"), { target: { value: "192.0.2.1:443" } });
    expect(within(editor).getByText(/connecting to port 443/)).toBeDefined();
    fireEvent.click(within(editor).getByRole("button", { name: /dependencies and attributes/i }));
    fireEvent.change(within(editor).getByLabelText("Add dependency"), { target: { value: "demo/postgres" } });
    const dependency = within(editor).getByLabelText("Add dependency").parentElement;
    if (!dependency) throw new Error("no dependency field");
    fireEvent.click(within(dependency).getByRole("button", { name: "Add" }));
    fireEvent.change(within(editor).getByLabelText("Attributes"), { target: { value: "ip=192.0.2.1\nrole = gateway" } });
    fireEvent.click(within(editor).getByRole("button", { name: "Done" }));

    expect(within(screen.getByRole("list", { name: "Declared resources" })).getByText("router")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/sources")).toBe(true);
    });
    expect(calls.find((c) => c.url === "/api/v1/settings/sources")?.body).toEqual({
      sources: [
        {
          kind: "manual",
          name: "inventory",
          zone: null,
          confirm_after: 2,
          resources: [
            {
              name: "router",
              type: "device",
              zone: null,
              attributes: { ip: "192.0.2.1", role: "gateway" },
              check: { kind: "tcp", host: "192.0.2.1", port: 443 },
              depends_on: ["demo/postgres"],
            },
          ],
        },
      ],
      revision: "r1", // refused if the settings changed since they were read
    });
  });

  it("keeps dependencies when a resource is renamed and drops them when it is deleted", async () => {
    const calls = stub();
    const settings: ConsoleSettings = {
      ...base,
      sources: [{ kind: "manual", confirm_after: 2, name: "homelab", zone: "home", resources: [
        { name: "router", type: "device" },
        { name: "nas", type: "host", depends_on: ["router"] },
      ] }],
    };
    renderPanel(<InventoryPanel settings={settings} submitLabel="Save" />);

    fireEvent.click(screen.getAllByRole("button", { name: "Edit" })[0] as HTMLElement);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "gateway" } });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.filter((c) => c.url === "/api/v1/settings/sources")).toHaveLength(1);
    });
    const saved = (calls.find((c) => c.url === "/api/v1/settings/sources")?.body as { sources: { resources: { name: string; depends_on?: string[] }[] }[] }).sources[0];
    expect(saved?.resources.find((r) => r.name === "nas")?.depends_on).toEqual(["gateway"]);

    fireEvent.click(screen.getByRole("button", { name: "Delete gateway" }));
    expect(screen.queryByText("gateway")).toBeNull();
  });
});

describe("inventory editing", () => {
  it("keeps what the form does not show: expected status codes and value types", async () => {
    const calls = stub();
    const settings: ConsoleSettings = {
      ...base,
      sources: [{ kind: "manual", confirm_after: 2, name: "homelab", zone: null, resources: [
        { name: "nas", type: "host", attributes: { port: 22, managed: true, note: "x" }, check: { kind: "http", url: "https://nas.example/", expect_status: [401] } },
      ] }],
    };
    renderPanel(<InventoryPanel settings={settings} submitLabel="Save" />);

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Zone"), { target: { value: "home" } });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/sources")).toBe(true);
    });
    const saved = (calls.find((c) => c.url === "/api/v1/settings/sources")?.body as { sources: { resources: ManualResource[] }[] }).sources[0]?.resources[0];
    expect(saved?.attributes).toEqual({ port: 22, managed: true, note: "x" });
    expect(saved?.check).toEqual({ kind: "http", url: "https://nas.example/", expect_status: [401] });
    expect(saved?.zone).toBe("home");
  });

  it("does not add CSV lines while a resource is open in the editor", () => {
    stub();
    renderPanel(<InventoryPanel settings={base} submitLabel="Save" />);

    fireEvent.click(screen.getByRole("button", { name: "+ Add resource" }));
    fireEvent.change(screen.getByLabelText("CSV"), { target: { value: "csv1,device,," } });

    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Add lines" }).disabled).toBe(true);
  });
});

describe("inventory and other sources", () => {
  it("renames references from other sources and keeps the order of the sources", async () => {
    const calls = stub();
    const settings: ConsoleSettings = {
      ...base,
      sources: [
        { kind: "manual", confirm_after: 2, name: "inventory", zone: null, resources: [{ name: "router", type: "device" }] },
        { kind: "manual", confirm_after: 2, name: "lab", zone: null, resources: [{ name: "photos", type: "service", depends_on: ["inventory/router"] }] },
      ],
    };
    renderPanel(<InventoryPanel settings={settings} submitLabel="Save" />);

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "gateway" } });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/sources")).toBe(true);
    });
    const body = calls.find((c) => c.url === "/api/v1/settings/sources")?.body as { sources: { name: string; resources: ManualResource[] }[] };
    expect(body.sources.map((s) => s.name)).toEqual(["inventory", "lab"]);
    expect(body.sources[1]?.resources[0]?.depends_on).toEqual(["inventory/gateway"]);
  });

  it("offers to load the current state when the settings changed meanwhile", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        if (url === "/api/v1/settings/sources") {
          return Promise.resolve(
            new Response(JSON.stringify({ detail: "The settings changed in the meantime." }), {
              status: 409,
              headers: { "content-type": "application/problem+json" },
            }),
          );
        }
        return Promise.resolve(Response.json(url === "/api/v1/sources" ? [] : url === "/api/v1/topology" ? { generated_at: "", resources: [], relations: [], truncated: false } : base));
      }),
    );
    const onReload = vi.fn();
    renderPanel(<InventoryPanel settings={base} submitLabel="Save" onReload={onReload} />);

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(await screen.findByRole("button", { name: "Load the current state" }));

    expect(screen.getByRole("alert").textContent).toContain("changed in the meantime");
    expect(onReload).toHaveBeenCalled();
  });
});

describe("backup", () => {
  const preview: ImportPreview = { valid: true, errors: [], added: ["homelab"], changed: [], removed: ["old"], unchanged: [], settings: ["demo: on → off"], notes: ["enter the AI provider's API key again (it is never exported)"] };

  it("previews an import, then applies it", async () => {
    const calls = stub({
      "/api/v1/settings/import/preview": () => preview,
      "/api/v1/settings/import": () => base,
    });
    const onSaved = vi.fn();
    renderPanel(<BackupPanel settings={base} submitLabel="Import" onSaved={onSaved} />);

    fireEvent.change(screen.getByLabelText("Configuration"), { target: { value: "version: 1\nsources: []" } });
    fireEvent.click(screen.getByLabelText(/Replace/));
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    const shown = await screen.findByLabelText("Import preview");
    expect(within(shown).getByText("homelab")).toBeDefined();
    expect(within(shown).getByText("old")).toBeDefined();
    expect(within(shown).getByText(/demo: on → off/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => {
      expect(onSaved).toHaveBeenCalled();
    });
    expect(calls.find((c) => c.url === "/api/v1/settings/import")?.body).toEqual({ content: "version: 1\nsources: []", mode: "replace" });
  });

  it("imports exactly what was previewed, and drops a preview the user moved past", async () => {
    let answer: (value: unknown) => void = () => undefined;
    const calls: Call[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) => {
        const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
        calls.push({ url, method: init?.method ?? "GET", body });
        if (url === "/api/v1/settings/import/preview") {
          const mode = (body as { mode: string }).mode;
          if (mode === "merge") {
            return new Promise((resolve) => { answer = resolve; }); // answered late
          }
          return Promise.resolve(Response.json({ ...preview, removed: ["old"] }));
        }
        return Promise.resolve(Response.json(base));
      }),
    );
    renderPanel(<BackupPanel settings={base} submitLabel="Import" />);

    fireEvent.change(screen.getByLabelText("Configuration"), { target: { value: "version: 1\nsources: []" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview" })); // merge, still running
    fireEvent.click(screen.getByLabelText(/Replace/));
    answer(Response.json({ ...preview, removed: [] })); // the merge answer arrives now
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("button", { name: "Import" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(within(await screen.findByLabelText("Import preview")).getByText("old")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/import")).toBe(true);
    });
    expect(calls.find((c) => c.url === "/api/v1/settings/import")?.body).toEqual({ content: "version: 1\nsources: []", mode: "replace" });
  });

  it("shows why a document cannot be imported and offers no import", async () => {
    stub({ "/api/v1/settings/import/preview": () => ({ ...preview, valid: false, errors: ["anchors and aliases are not allowed"] }) });
    renderPanel(<BackupPanel settings={base} submitLabel="Import" />);

    fireEvent.change(screen.getByLabelText("Configuration"), { target: { value: "a: &x 1" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    expect((await screen.findByRole("alert")).textContent).toBe("anchors and aliases are not allowed");
    expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
  });
});
