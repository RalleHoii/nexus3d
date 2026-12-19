// Findings of the independent review of stage 2a, one test each.
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings, ManualResource, Resource, Source } from "../api/client";
import { InventoryTable } from "../console/InventoryTable";
import { AssistantPanel } from "../settings/panels";
import { presetOf } from "../settings/providers";
import { managedOf } from "./managed";
import { ResourceForm } from "./ResourceForm";
import { ToastProvider } from "./Toasts";
import type { ResourceActions } from "./useResourceActions";
import { type ZoneActions, useZoneActions } from "./useZoneActions";
import { signedIn } from "../test/session";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function resource(id: string, name: string): Resource {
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
  };
}

describe("where the data goes (F5)", () => {
  it("follows the address, not a stored label", () => {
    expect(presetOf("openai-compatible", "https://llm.example.net/v1", "openrouter").id).toBe("custom");
    expect(presetOf("openai-compatible", "https://llm.example.net/v1", "ollama").id).toBe("custom");
    expect(presetOf("openai-compatible", "http://192.168.1.10:11434/v1", "ollama").id).toBe("ollama");
    expect(presetOf("openai-compatible", "http://ollama.local:11434/v1", "lmstudio").id).toBe("lmstudio");
  });

  it("is not said to stay on your hardware when the address is a hosted one", () => {
    const settings = {
      assistant: { provider: "openai-compatible", model: "m", base_url: "https://llm.example.net/v1", effort: "high", preset: "ollama", require_zdr: false, api_key_set: true, pinned: false, active: true },
    } as unknown as ConsoleSettings;
    render(
      <QueryClientProvider client={signedIn()}>
        <AssistantPanel settings={settings} submitLabel="Save" />
      </QueryClientProvider>,
    );
    const shown = screen.getByText(/Where the data goes/).parentElement?.textContent ?? "";
    expect(shown).not.toMatch(/your own hardware/);
    expect(shown).toContain("llm.example.net");
  });
});

describe("the resource form (F11)", () => {
  it("keeps subnet and VLAN when a network becomes another type", () => {
    const onSubmit = vi.fn();
    const value: ManualResource = { name: "lan", type: "network", attributes: { subnet: "192.0.2.0/24", vlan: 10, site: "home" } };
    render(<ResourceForm label="Edit" value={value} options={[]} submitLabel="Save" onSubmit={onSubmit} onCancel={() => undefined} />);
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "host" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ attributes: { site: "home", subnet: "192.0.2.0/24", vlan: 10 } }));
  });

  it("checks a network's subnet and VLAN before saving", () => {
    const onSubmit = vi.fn();
    render(<ResourceForm label="New" value={{ name: "lan", type: "network" }} options={[]} submitLabel="Save" onSubmit={onSubmit} onCancel={() => undefined} />);
    fireEvent.change(screen.getByLabelText("VLAN"), { target: { value: "5000" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText(/VLAN is a number from 1 to 4094/)).toBeDefined();
  });
});

describe("the table (F12)", () => {
  it("drops rows that leave the view from the selection", () => {
    const inventory: Source = { id: "s1", name: "inventory", kind: "manual", capabilities: [], last_sync_at: null, last_sync_error: null, resource_count: 1, managed_by: "console" };
    const actions = { managed: (r: Resource) => managedOf(r, inventory), bulk: vi.fn() } as unknown as ResourceActions;
    const props = {
      sourceById: new Map([["s1", inventory]]),
      selectedId: null,
      onSelect: () => undefined,
      onMenu: () => undefined,
      actions,
      zones: [],
    };
    const both = [resource("1", "a"), resource("2", "b")];
    const view = render(<InventoryTable resources={both} {...props} />);
    fireEvent.click(screen.getByLabelText("Select all"));
    view.rerender(<InventoryTable resources={[both[0] as Resource]} {...props} />);
    view.rerender(<InventoryTable resources={both} {...props} />);
    const bar = screen.getByRole("toolbar", { name: "Bulk actions" });
    expect(within(bar).getByText("1 selected")).toBeDefined();
    expect(screen.getByLabelText<HTMLInputElement>("Select b").checked).toBe(false);
  });
});

describe("deleting a zone (F10)", () => {
  it("offers no Undo when zones in it moved to its parent", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(Response.json({ zone: { name: "room", parent: "site" }, moved: 0, kept: [], children: ["rack"] }))),
    );
    const holder: { actions?: ZoneActions } = {};
    function Probe() {
      holder.actions = useZoneActions();
      return null;
    }
    render(
      <QueryClientProvider client={signedIn()}>
        <ToastProvider>
          <Probe />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await act(async () => {
      await holder.actions?.remove("room");
    });
    await waitFor(() => {
      expect(screen.getByText(/Zone room deleted/)).toBeDefined();
    });
    expect(screen.queryByRole("button", { name: /Undo/ })).toBeNull();
  });
});
