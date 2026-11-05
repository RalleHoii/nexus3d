import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings, Group, User } from "../api/client";
import { signedIn } from "../test/session";
import { SecurityPanel } from "./SecurityPanel";
import { UsersPanel } from "./UsersPanel";

const admin: User = {
  id: "u-admin",
  username: "admin",
  role: "admin",
  disabled: false,
  created_at: "2026-01-01T00:00:00Z",
  last_login_at: "2026-01-15T11:00:00Z",
  group_ids: [],
  second_factor: true,
  sessions: 1,
};
const vera: User = { ...admin, id: "u-vera", username: "vera", role: "viewer", group_ids: ["g-home"], second_factor: false };
const home: Group = { id: "g-home", name: "home-team", all_zones: false, zones: ["home"], members: ["vera"] };

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let factors: { totp: boolean; recovery_codes_left: number; passkeys: never[]; required: boolean };

beforeEach(() => {
  calls = [];
  factors = { totp: true, recovery_codes_left: 10, passkeys: [], required: false };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      const json = (value: unknown, status = 200) => Promise.resolve(Response.json(value, { status }));
      if (url === "/api/v1/users") return json([admin, vera]);
      if (url === "/api/v1/groups" && method === "GET") return json([home]);
      if (url === "/api/v1/groups" && method === "POST") return json({ ...home, id: "g-new", ...(body as object), members: [] }, 201);
      if (url === "/api/v1/invitations" && method === "GET") return json([]);
      if (url === "/api/v1/invitations" && method === "POST") {
        return json(
          {
            id: "i-1",
            role: (body as { role: string }).role,
            group_ids: [],
            note: null,
            created_by: "admin",
            created_at: "2026-01-15T12:00:00Z",
            expires_at: "2026-01-18T12:00:00Z",
            used_at: null,
            used_by: null,
            token: "the-one-time-invitation-token",
          },
          201,
        );
      }
      if (url === "/api/v1/users/u-vera" && method === "PUT") return json({ ...vera, ...(body as object) });
      if (url === "/api/v1/zones") return json([{ name: "home", color: null, description: null, parent: null, declared: true, resources: 1, fixed: [] }, { name: "office", color: null, description: null, parent: null, declared: true, resources: 0, fixed: [] }]);
      if (url === "/api/v1/account/second-factors") return json(factors);
      if (url === "/api/v1/settings/security") return json({ ...settings, require_2fa_admins: true });
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const settings: ConsoleSettings = {
  demo: { enabled: false, pinned: false },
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

function renderPanel(node: React.ReactNode) {
  render(<QueryClientProvider client={signedIn("admin")}>{node}</QueryClientProvider>);
}

describe("the users panel", () => {
  it("lists accounts with what they see and changes a role", async () => {
    renderPanel(<UsersPanel />);
    const accounts = await screen.findByRole("region", { name: "Accounts" });
    expect(await within(accounts).findByText(/sees home/)).toBeDefined();
    expect(within(accounts).getByText(/sees everything/)).toBeDefined();
    fireEvent.change(within(accounts).getByLabelText("Role of vera"), { target: { value: "operator" } });
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PUT")).toEqual({ url: "/api/v1/users/u-vera", method: "PUT", body: { role: "operator" } });
    });
  });

  it("offers no disabling or deleting of one's own account", async () => {
    renderPanel(<UsersPanel />);
    const accounts = await screen.findByRole("region", { name: "Accounts" });
    await within(accounts).findByText("vera");
    const mine = within(accounts).getByText("admin").closest("li") as HTMLElement;
    fireEvent.click(within(mine).getByRole("button", { name: "More…" }));
    expect(within(mine).queryByRole("button", { name: "Disable" })).toBeNull();
    expect(within(mine).queryByRole("button", { name: "Delete…" })).toBeNull();
  });

  it("shows an invitation link once and then forgets it", async () => {
    renderPanel(<UsersPanel />);
    const form = await screen.findByRole("form", { name: "New invitation" });
    fireEvent.change(within(form).getByLabelText("Role of the invited person"), { target: { value: "operator" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create invitation link" }));
    const link = await screen.findByLabelText("Invitation link");
    expect(link.textContent).toBe(`${window.location.origin}/?invite=the-one-time-invitation-token`);
    expect(calls.find((c) => c.url === "/api/v1/invitations" && c.method === "POST")?.body).toEqual({
      role: "operator",
      group_ids: [],
      note: null,
    });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Invitation link")).toBeNull();
  });

  it("creates a group from the known zones", async () => {
    renderPanel(<UsersPanel />);
    const groups = await screen.findByRole("region", { name: "Groups" });
    fireEvent.click(within(groups).getByRole("button", { name: "New group" }));
    const form = within(groups).getByRole("form", { name: "New group" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "office-team" } });
    fireEvent.click(await within(form).findByLabelText("office"));
    fireEvent.click(within(form).getByRole("button", { name: "Create group" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/groups" && c.method === "POST")?.body).toEqual({
        name: "office-team",
        all_zones: false,
        zones: ["office"],
      });
    });
  });
});

describe("the security panel", () => {
  it("requires a second factor of administrators", async () => {
    renderPanel(<SecurityPanel settings={settings} submitLabel="Save" />);
    fireEvent.click(screen.getByLabelText(/Administrators must use a second factor/));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Save" }).hasAttribute("disabled")).toBe(false);
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/settings/security")?.body).toEqual({ require_2fa_admins: true });
    });
  });

  it("asks an administrator without a second factor to set one up first", async () => {
    factors = { totp: false, recovery_codes_left: 0, passkeys: [], required: false };
    renderPanel(<SecurityPanel settings={settings} submitLabel="Save" />);
    fireEvent.click(screen.getByLabelText(/Administrators must use a second factor/));
    expect(await screen.findByText(/Set up your own second factor first/)).toBeDefined();
    expect(screen.getByRole("button", { name: "Save" }).hasAttribute("disabled")).toBe(true);
  });

  it("lets administrators choose what checks may reach (finding 1 of 2026-11-05)", async () => {
    renderPanel(<SecurityPanel settings={settings} submitLabel="Save" />);
    const section = screen.getByRole("region", { name: "Outbound checks" });
    expect(within(section).getByLabelText<HTMLInputElement>(/Private networks/).checked).toBe(true);
    expect(within(section).getByLabelText<HTMLInputElement>(/This machine/).checked).toBe(false);
    fireEvent.click(within(section).getByLabelText(/This machine/));
    fireEvent.change(within(section).getByLabelText(/Only these private networks/), {
      target: { value: "192.168.1.0/24\n10.0.0.0/8" },
    });
    fireEvent.click(within(section).getByRole("button", { name: "Save rules" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/settings/egress")?.body).toEqual({
        lan: true,
        loopback: true,
        networks: ["192.168.1.0/24", "10.0.0.0/8"],
      });
    });
  });

  it("shows a requirement fixed by the server", () => {
    renderPanel(<SecurityPanel settings={{ ...settings, require_2fa_admins: true, require_2fa_pinned: true }} submitLabel="Save" />);
    expect(screen.getByText(/NEXUS3D_REQUIRE_2FA_ADMINS/)).toBeDefined();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});
