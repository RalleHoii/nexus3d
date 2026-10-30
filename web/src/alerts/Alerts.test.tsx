import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Alert, AlertChannel, Role } from "../api/client";
import { AlertsPanel } from "../settings/AlertsPanel";
import { signedIn } from "../test/session";
import { AlertBell } from "./AlertBell";

const firing: Alert = {
  id: "a1",
  rule: "outages",
  trigger: "incident",
  state: "firing",
  title: "cert-shop down",
  severity: "down",
  zones: ["edge-vps"],
  resource_ids: [],
  incident_id: "i1",
  simulated: true,
  silenced: false,
  started_at: "2026-01-15T11:58:00Z",
  fired_at: "2026-01-15T12:00:00Z",
  resolved_at: null,
  acknowledged_at: null,
  acknowledged_by: null,
  deliveries: [{ channel: "mail", kind: "firing", state: "failed", error: "smtp_auth", at: "2026-01-15T12:00:00Z" }],
};

const mail: AlertChannel = {
  id: "c1",
  name: "mail",
  kind: "email",
  enabled: true,
  settings: { host: "mail.example.org", port: 587, tls: "starttls", sender: "a@example.org", recipients: ["b@example.org"] },
  secret_set: false,
  last_state: null,
  last_error: null,
  last_at: null,
};

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let mailWithPassword = false;

beforeEach(() => {
  calls = [];
  mailWithPassword = false;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      const json = (value: unknown, status = 200) => Promise.resolve(Response.json(value, { status }));
      if (url.startsWith("/api/v1/alerts?state=open")) return json([firing]);
      if (url.startsWith("/api/v1/alerts?state=resolved")) return json([]);
      if (url === "/api/v1/alerts/a1/acknowledge") return json({ ...firing, acknowledged_at: "x", acknowledged_by: "otto" });
      if (url === "/api/v1/alerts/silences" && method === "GET") return json([]);
      if (url === "/api/v1/alerts/silences" && method === "POST") return json({}, 201);
      if (url === "/api/v1/zones") return json([{ name: "edge-vps", color: null, description: null, parent: null, declared: false, resources: 8, fixed: [] }]);
      if (url === "/api/v1/alerts/channels" && method === "GET") return json([{ ...mail, secret_set: mailWithPassword }]);
      if (url === "/api/v1/alerts/channels/c1" && method === "PUT") return json(mail);
      if (url === "/api/v1/alerts/channels" && method === "POST") return json({ ...mail, id: "c2" }, 201);
      if (url === "/api/v1/alerts/channels/c1/test") return json({ sent: false, error: "smtp_auth" });
      if (url === "/api/v1/alerts/rules" && method === "GET") return json([]);
      if (url === "/api/v1/alerts/rules" && method === "POST") return json({ id: "r1", ...(body as object) }, 201);
      if (url === "/api/v1/topology") return json({ generated_at: "", resources: [], relations: [], truncated: false });
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderBell(role: Role) {
  render(
    <QueryClientProvider client={signedIn(role)}>
      <AlertBell onSettings={role === "admin" ? () => undefined : null} />
    </QueryClientProvider>,
  );
}

describe("the bell", () => {
  it("counts firing alerts and lets an operator acknowledge and mute", async () => {
    renderBell("operator");
    const bell = await screen.findByRole("button", { name: "Alerts: 1 firing" });
    fireEvent.click(bell);
    const panel = screen.getByRole("dialog", { name: "Alerts" });
    expect(within(panel).getByText("cert-shop down")).toBeDefined();
    // The alert opens its incident in the console.
    expect(within(panel).getByRole("link", { name: "cert-shop down" }).getAttribute("href")).toBe("#/incident/i1");
    expect(within(panel).getByText(/Not delivered: mail \(smtp_auth\)/)).toBeDefined();
    fireEvent.click(within(panel).getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/alerts/a1/acknowledge" && c.method === "POST")).toBe(true);
    });
    const mute = within(panel).getByRole("form", { name: "Mute a zone" });
    fireEvent.change(await within(mute).findByLabelText("Zone"), { target: { value: "edge-vps" } });
    fireEvent.change(within(mute).getByLabelText("Reason"), { target: { value: "renewal" } });
    fireEvent.click(within(mute).getByRole("button", { name: "Mute" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/alerts/silences" && c.method === "POST")?.body).toEqual({
        zone: "edge-vps",
        reason: "renewal",
        minutes: 60,
      });
    });
  });

  it("lets a viewer only look", async () => {
    renderBell("viewer");
    fireEvent.click(await screen.findByRole("button", { name: "Alerts: 1 firing" }));
    const panel = screen.getByRole("dialog", { name: "Alerts" });
    expect(within(panel).queryByRole("button", { name: "Acknowledge" })).toBeNull();
    expect(within(panel).queryByRole("form", { name: "Mute a zone" })).toBeNull();
    expect(within(panel).queryByRole("button", { name: /Rules and channels/ })).toBeNull();
  });
});

describe("the alerts settings", () => {
  function renderPanel() {
    render(
      <QueryClientProvider client={signedIn("admin")}>
        <AlertsPanel />
      </QueryClientProvider>,
    );
  }

  it("adds a Discord channel with its webhook URL, sent once and never shown", async () => {
    renderPanel();
    const channels = await screen.findByRole("region", { name: "Channels" });
    fireEvent.click(within(channels).getByRole("button", { name: "New channel" }));
    const form = within(channels).getByRole("form", { name: "New channel" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "chat" } });
    fireEvent.change(within(form).getByLabelText("Kind"), { target: { value: "discord" } });
    fireEvent.change(within(form).getByLabelText(/Webhook URL/), {
      target: { value: "https://discord.com/api/webhooks/1/abc" },
    });
    expect(within(form).getByLabelText(/Webhook URL/).getAttribute("type")).toBe("password");
    fireEvent.click(within(form).getByRole("button", { name: "Add channel" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/alerts/channels" && c.method === "POST")?.body).toEqual({
        name: "chat",
        kind: "discord",
        enabled: true,
        settings: {},
        secret: "https://discord.com/api/webhooks/1/abc",
      });
    });
  });

  it("says why a test message did not go out", async () => {
    renderPanel();
    const channels = await screen.findByRole("region", { name: "Channels" });
    fireEvent.click(await within(channels).findByRole("button", { name: "Send test" }));
    expect(
      await within(channels).findByText("Not sent (smtp_auth). The mail server refused the user name or password."),
    ).toBeDefined();
  });

  it("adds a rule for zones with a delay and a channel", async () => {
    renderPanel();
    const rules = await screen.findByRole("region", { name: "Rules" });
    await within(await screen.findByRole("region", { name: "Channels" })).findByText("mail");
    fireEvent.click(within(rules).getByRole("button", { name: "New rule" }));
    const form = within(rules).getByRole("form", { name: "New rule" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "edge" } });
    fireEvent.change(within(form).getByLabelText("For"), { target: { value: "zones" } });
    fireEvent.click(await within(form).findByLabelText("edge-vps"));
    fireEvent.click(within(form).getByLabelText("mail"));
    fireEvent.click(within(form).getByRole("button", { name: "Add rule" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/alerts/rules" && c.method === "POST")?.body).toEqual({
        name: "edge",
        enabled: true,
        trigger: "incident",
        scope: { kind: "zones", values: ["edge-vps"] },
        channel_ids: ["c1"],
        delay_seconds: 120,
        repeat_minutes: 0,
        notify_resolved: true,
      });
    });
  });

  it("removes a stored SMTP password only when asked", async () => {
    mailWithPassword = true;
    renderPanel();
    const channels = await screen.findByRole("region", { name: "Channels" });
    fireEvent.click(await within(channels).findByRole("button", { name: "Edit" }));
    const form = within(channels).getByRole("form", { name: "Edit channel mail" });
    expect(within(form).getByText(/a new server, port, encryption or user needs it again/)).toBeDefined();
    fireEvent.click(within(form).getByLabelText("Remove the stored password"));
    fireEvent.click(within(form).getByRole("button", { name: "Save channel" }));
    await waitFor(() => {
      const put = calls.find((c) => c.url === "/api/v1/alerts/channels/c1" && c.method === "PUT");
      expect((put?.body as { secret?: string } | undefined)?.secret).toBe("");
    });
  });
});
