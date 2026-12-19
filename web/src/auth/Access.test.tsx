import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings, Resource, Role, Source } from "../api/client";
import { Console } from "../console/Console";
import { signedIn } from "../test/session";

/** A settings section's name: its title, without the hint shown under it. */
function sectionName(tab: HTMLElement): string | null | undefined {
  return tab.querySelector("span:not([aria-hidden])")?.textContent;
}

// The console offers what the role may do (ADR 0020); the server checks it again.

const OUTSIDE = "00000000-0000-0000-0000-000000000000";

const router: Resource = {
  id: "r1",
  source_id: "s-inv",
  external_id: "router",
  type: "device",
  name: "router",
  zone: "home",
  attributes: {},
  status: "healthy",
  stale: false,
  simulated: false,
  flapping: false, unconfirmed: false,
  last_seen_at: "2026-01-15T12:00:00Z",
};

const inventory: Source = {
  id: "s-inv",
  name: "inventory",
  kind: "manual",
  capabilities: [],
  last_sync_at: "2026-01-15T12:00:00Z",
  last_sync_error: null,
  resource_count: 1, managed_by: "console",
};

const settings: ConsoleSettings = {
  demo: { enabled: false, pinned: false },
  sources: [{ kind: "manual", confirm_after: 2, name: "inventory", zone: null, resources: [{ name: "router", type: "device" }] }],
  file_sources: [],
  shadowed_sources: [],
  assistant: { provider: "none", model: null, base_url: null, effort: "high", preset: null, require_zdr: false, api_key_set: false, pinned: false, active: false },
  proxy: { behind_proxy: false, pinned: false, detected: false },
  onboarding_done: false,
  revision: "r1",
  require_2fa_admins: false,
  require_2fa_pinned: false,
  ai: { enabled: true, pinned: false },
  appearance: { theme_default: null },
};

let current: ConsoleSettings;

beforeEach(() => {
  current = settings;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      const json = (value: unknown) => Promise.resolve(Response.json(value));
      if (url === "/api/v1/topology") {
        return json({ generated_at: "", resources: [router], relations: [], truncated: false });
      }
      if (url === "/api/v1/sources") return json([inventory]);
      if (url === "/api/v1/settings") return json(current);
      if (url === "/api/v1/zones") return json([]);
      if (url === "/api/v1/account") {
        return json({ username: "admin", role: "admin", zones: null, second_factor: false, needs_second_factor: false });
      }
      if (url === "/api/v1/account/second-factors") {
        return json({ totp: false, recovery_codes_left: 0, passkeys: [], required: false });
      }
      if (url === "/api/v1/diagnoses/assistant") {
        return json({ enabled: false, provider: "none", model: null, endpoint: null, sends: [] });
      }
      if (url === "/api/v1/resources/r1") {
        return json({
          ...router,
          signals: [],
          relations_out: [{ id: "rel-1", from_id: "r1", to_id: OUTSIDE, type: "depends_on", origin: "declared" }],
          relations_in: [],
        });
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

function renderAs(role: Role) {
  render(
    <QueryClientProvider client={signedIn(role)}>
      <Console />
    </QueryClientProvider>,
  );
}

async function openDetails() {
  fireEvent.click(await screen.findByText("router", { selector: "[data-resource-id] *, [data-resource-id]" }));
  return screen.findByRole("complementary", { name: "Resource details" });
}

describe("a viewer", () => {
  it("is offered no change, no investigation and no settings", async () => {
    renderAs("viewer");
    await screen.findByText("1 resources");
    expect(screen.queryByRole("button", { name: /Add/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Settings" })).toBeNull();
    expect(screen.getByRole("button", { name: /viewer/ })).toBeDefined();

    const panel = await openDetails();
    expect(await within(panel).findByText(/started by operators and administrators/)).toBeDefined();
    expect(within(panel).queryByRole("button", { name: /Investigate this/ })).toBeNull();

    fireEvent.contextMenu(screen.getAllByText("router")[0] as HTMLElement);
    const menu = await screen.findByRole("menu");
    for (const name of ["Investigate", "Edit…", "Delete"]) {
      const item = within(menu).getByRole("menuitem", { name: new RegExp(name) });
      expect(item.getAttribute("aria-disabled") === "true" || item.hasAttribute("disabled")).toBe(true);
    }
    expect(within(menu).getByText(/Viewers only look/)).toBeDefined();
  });

  it("gets no add dialog from the N key and no add commands in the palette", async () => {
    renderAs("viewer");
    await screen.findByText("1 resources");
    fireEvent.keyDown(window, { key: "n" });
    expect(screen.queryByRole("dialog", { name: /Add/ })).toBeNull();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const palette = await screen.findByRole("dialog");
    expect(within(palette).queryByText("Add website")).toBeNull();
    expect(within(palette).queryByText("Export configuration")).toBeNull();
    expect(within(palette).queryByText(/Settings:/)).toBeNull();
  });

  it("never sees the setup assistant, even when it is not done", async () => {
    renderAs("viewer");
    expect(await screen.findByText("1 resources")).toBeDefined();
    expect(screen.queryByText(/setup assistant/i)).toBeNull();
  });
});

describe("an operator", () => {
  it("changes the inventory but sees only the zones in the settings", async () => {
    renderAs("operator");
    await screen.findByText("1 resources");
    expect(screen.getByRole("button", { name: /Add/ })).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const tabs = await screen.findByRole("tablist", { name: "Settings sections" });
    expect(within(tabs).getAllByRole("tab").map(sectionName)).toEqual(["Zones"]);
  });

  it("gets no Docker host and no import in the add dialog", async () => {
    renderAs("operator");
    await screen.findByText("1 resources");
    fireEvent.click(screen.getByRole("button", { name: /Add/ }));
    const dialog = await screen.findByRole("dialog");
    const names = within(dialog).getAllByRole("tab").map((t) => t.textContent);
    expect(names.some((n) => n.includes("Docker host"))).toBe(false);
    expect(names.some((n) => n.includes("Import"))).toBe(false);
    expect(names.some((n) => n.includes("Website"))).toBe(true);
  });
});

describe("an administrator", () => {
  it("has every settings section, including users and security", async () => {
    current = { ...settings, onboarding_done: true };
    renderAs("admin");
    await screen.findByText("1 resources");
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const tabs = await screen.findByRole("tablist", { name: "Settings sections" });
    const names = within(tabs).getAllByRole("tab").map(sectionName);
    expect(names).toContain("Users");
    expect(names).toContain("Security");
    expect(names).toContain("Docker");
  });
});

describe("relations into hidden zones", () => {
  it("are shown as outside the area, without a name", async () => {
    renderAs("viewer");
    const panel = await openDetails();
    expect(await within(panel).findByText("outside your area")).toBeDefined();
  });
});

describe("the account", () => {
  it("is a visible button that says when two-factor sign-in is off and opens it", async () => {
    current = { ...settings, onboarding_done: true };
    renderAs("admin");
    const button = await screen.findByRole("button", { name: /Account of admin/ });
    expect(await within(button).findByText("2FA off")).toBeDefined();
    fireEvent.click(button);
    const dialog = await screen.findByRole("dialog", { name: "Account" });
    expect(await within(dialog).findByRole("region", { name: "Authenticator app" })).toBeDefined();
    expect(within(dialog).getByText(/^Build /)).toBeDefined();
  });

  it("is in the command palette", async () => {
    current = { ...settings, onboarding_done: true };
    renderAs("viewer");
    await screen.findByText("1 resources");
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const palette = await screen.findByRole("dialog");
    fireEvent.click(within(palette).getByText(/Two-factor sign-in \(2FA\)/));
    expect(await screen.findByRole("dialog", { name: "Account" })).toBeDefined();
  });
});
