import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, type ConsoleSettings, type ManualResource, type Resource, type Source } from "../api/client";
import { InventoryTable } from "../console/InventoryTable";
import { sortResources } from "../console/sortResources";
import { AssistantPanel } from "../settings/panels";
import { ConnectDialog } from "./ConnectDialog";
import { managedOf } from "./managed";
import { ResourceForm } from "./ResourceForm";
import type { ResourceActions } from "./useResourceActions";
import { signedIn } from "../test/session";

function resource(id: string, name: string, extra: Partial<Resource> = {}): Resource {
  return {
    id,
    source_id: "s1",
    external_id: name,
    type: "host",
    name,
    zone: null,
    attributes: {},
    tags: [],
    status: "healthy",
    stale: false,
    simulated: false,
    flapping: false, unconfirmed: false,
    last_seen_at: "2026-01-01T00:00:00Z",
    ...extra,
  };
}

const inventory: Source = {
  id: "s1",
  name: "inventory",
  kind: "manual",
  capabilities: [],
  last_sync_at: null,
  last_sync_error: null,
  resource_count: 1, managed_by: "console",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("sorting the table", () => {
  const rs = [
    resource("1", "b", { status: "healthy", zone: "z2" }),
    resource("2", "a", { status: "down", zone: null }),
    resource("3", "c", { status: "down", zone: "z1" }),
  ];
  it("puts the most urgent first, then by name", () => {
    expect(sortResources(rs, "status", true, () => "").map((r) => r.name)).toEqual(["a", "c", "b"]);
  });
  it("sorts by zone with resources without one last, and reverses", () => {
    expect(sortResources(rs, "zone", true, () => "").map((r) => r.name)).toEqual(["c", "b", "a"]);
    expect(sortResources(rs, "zone", false, () => "").map((r) => r.name)).toEqual(["a", "b", "c"]);
  });
});

describe("the inventory table", () => {
  it("selects a range with Shift and runs a bulk action on it", async () => {
    const bulk = vi.fn(() => Promise.resolve());
    const actions = {
      managed: (r: Resource) => managedOf(r, inventory),
      bulk,
    } as unknown as ResourceActions;
    const rows = ["alpha", "beta", "gamma", "delta"].map((n, i) => resource(String(i), n));
    render(
      <InventoryTable
        resources={rows}
        sourceById={new Map([["s1", inventory]])}
        selectedId={null}
        onSelect={() => undefined}
        onMenu={() => undefined}
        actions={actions}
        zones={["rack"]}
      />,
    );
    const table = screen.getByRole("table", { name: "Resources" });
    fireEvent.click(within(table).getByRole("button", { name: "Name" }));
    fireEvent.click(within(table).getByLabelText("Select alpha"));
    fireEvent.click(within(table).getByLabelText("Select delta"), { shiftKey: true });
    // alpha, beta, delta by name: gamma is outside the range.
    expect(within(table).getByLabelText<HTMLInputElement>("Select beta").checked).toBe(true);
    expect(within(table).getByLabelText<HTMLInputElement>("Select gamma").checked).toBe(false);

    const bar = screen.getByRole("toolbar", { name: "Bulk actions" });
    expect(within(bar).getByText("3 selected")).toBeDefined();
    fireEvent.change(within(bar).getByLabelText("Move to zone"), { target: { value: "rack" } });
    fireEvent.click(within(bar).getByRole("button", { name: "Move" }));
    await waitFor(() => {
      expect(bulk).toHaveBeenCalledTimes(1);
    });
    const [targets, change] = bulk.mock.calls[0] as unknown as [Resource[], unknown];
    expect(targets.map((r) => r.name)).toEqual(["alpha", "beta", "delta"]);
    expect(change).toEqual({ action: "zone", zone: "rack" });
  });
});

describe("connecting", () => {
  it("preselects the fitting type and connects with Enter", async () => {
    const onConnect = vi.fn(() => Promise.resolve());
    const onClose = vi.fn();
    render(
      <ConnectDialog
        from={resource("1", "app", { type: "container" })}
        to={resource("2", "docker-1", { type: "host" })}
        onConnect={onConnect}
        onClose={onClose}
      />,
    );
    const runsOn = screen.getByRole("radio", { name: /app runs on docker-1/ });
    expect((runsOn as HTMLInputElement).checked).toBe(true);
    expect(document.activeElement).toBe(runsOn);
    fireEvent.keyDown(runsOn, { key: "Enter" });
    await waitFor(() => {
      expect(onClose).toHaveBeenCalled();
    });
    expect(onConnect).toHaveBeenCalledWith("runs_on");
  });

  it("keeps the dialog open with the server's reason", async () => {
    render(
      <ConnectDialog
        from={resource("1", "a", { type: "device" })}
        to={resource("2", "b", { type: "device" })}
        onConnect={() => Promise.reject(new ApiError(409, "POST failed", "'a' has this relation already"))}
        onClose={() => undefined}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "'a' has this relation already");
  });
});

describe("the resource form", () => {
  it("writes runs on, connections, networks, tags and a network's subnet and VLAN", () => {
    const onSubmit = vi.fn();
    const value: ManualResource = { name: "lan", type: "network", attributes: { subnet: "192.0.2.0/24", vlan: 10, site: "home" } };
    render(<ResourceForm label="Edit" value={value} options={[]} submitLabel="Save" onSubmit={onSubmit} onCancel={() => undefined} />);
    expect(screen.getByLabelText<HTMLInputElement>("Subnet").value).toBe("192.0.2.0/24");
    fireEvent.change(screen.getByLabelText("VLAN"), { target: { value: "20" } });
    fireEvent.change(screen.getByLabelText("Tags"), { target: { value: "Core, lab core" } });
    fireEvent.change(screen.getByLabelText("Runs on"), { target: { value: "pve" } });
    fireEvent.change(screen.getByLabelText("Add connection"), { target: { value: "switch" } });
    fireEvent.keyDown(screen.getByLabelText("Add connection"), { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        attributes: { site: "home", subnet: "192.0.2.0/24", vlan: 20 },
        runs_on: "pve",
        connects_to: ["switch"],
        tags: ["core", "lab"],
      }),
    );
    expect(onSubmit.mock.calls[0]?.[0]).not.toHaveProperty("member_of");
  });
});

describe("AI provider presets", () => {
  it("fill in OpenRouter's address, say where data goes and require zero retention", async () => {
    const settings = {
      assistant: { provider: "none", model: null, base_url: null, effort: "high", preset: null, require_zdr: false, api_key_set: false, pinned: false, active: false },
    } as unknown as ConsoleSettings;
    const bodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((_url: string, init?: RequestInit) => {
        bodies.push(JSON.parse(init?.body as string));
        return Promise.resolve(Response.json(settings));
      }),
    );
    const client = signedIn();
    render(
      <QueryClientProvider client={client}>
        <AssistantPanel settings={settings} submitLabel="Save" />
      </QueryClientProvider>,
    );
    expect(screen.queryByText(/Local model/)).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /OpenRouter/ }));
    expect(screen.getByLabelText<HTMLInputElement>("Server address").value).toBe("https://openrouter.ai/api/v1");
    expect(screen.getByText(/passes the request on to the provider/)).toBeDefined();
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "some/model" } });
    fireEvent.click(screen.getByRole("checkbox", { name: /without data retention/ }));
    fireEvent.change(screen.getByLabelText("API key"), { target: { value: "fake-key" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(bodies).toHaveLength(1);
    });
    expect(bodies[0]).toMatchObject({
      provider: "openai-compatible",
      base_url: "https://openrouter.ai/api/v1",
      model: "some/model",
      preset: "openrouter",
      require_zdr: true,
    });
  });
});
