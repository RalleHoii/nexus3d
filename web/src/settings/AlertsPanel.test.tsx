import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { signedIn } from "../test/session";
import { AlertsPanel } from "./AlertsPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("adds an ntfy channel with its topic and no token", async () => {
  const posted: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/alerts/channels" && init?.method === "POST") {
        posted.push(JSON.parse(init.body as string));
        return Promise.resolve(Response.json({ id: "c1" }, { status: 201 }));
      }
      if (url.startsWith("/api/v1/alerts") || url === "/api/v1/zones") return Promise.resolve(Response.json([]));
      if (url === "/api/v1/topology") {
        return Promise.resolve(Response.json({ generated_at: "", resources: [], relations: [], truncated: false }));
      }
      return Promise.resolve(Response.json({}));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <AlertsPanel />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: /New channel/ }));
  const form = screen.getByRole("form", { name: "New channel" });
  fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "phone" } });
  fireEvent.change(within(form).getByLabelText("Kind"), { target: { value: "ntfy" } });
  fireEvent.change(within(form).getByLabelText("Topic address"), { target: { value: "https://ntfy.sh/nexus-7f3" } });
  expect(within(form).getByLabelText<HTMLInputElement>("Access token (optional)").required).toBe(false);
  fireEvent.submit(form);
  await waitFor(() => {
    expect(posted).toEqual([{ name: "phone", kind: "ntfy", enabled: true, settings: { url: "https://ntfy.sh/nexus-7f3" } }]);
  });
});

it("explains why a test message was refused, in fixed words", async () => {
  const channel = {
    id: "c1",
    name: "phone",
    kind: "telegram",
    enabled: true,
    settings: { chat_id: "42" },
    secret_set: true,
    last_state: "failed",
    last_error: "telegram_chat",
    last_at: null,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/alerts/channels/c1/test" && init?.method === "POST") {
        return Promise.resolve(Response.json({ sent: false, error: "telegram_start" }));
      }
      if (url === "/api/v1/alerts/channels") return Promise.resolve(Response.json([channel]));
      if (url.startsWith("/api/v1/alerts") || url === "/api/v1/zones") return Promise.resolve(Response.json([]));
      if (url === "/api/v1/topology") {
        return Promise.resolve(Response.json({ generated_at: "", resources: [], relations: [], truncated: false }));
      }
      return Promise.resolve(Response.json({}));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <AlertsPanel />
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/Telegram cannot find this chat/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Send test" }));
  const status = await screen.findByRole("status");
  expect(status.textContent).toBe(
    "Not sent (telegram_start). The bot may not write to you yet. Open the bot in Telegram and send it /start.",
  );
  expect(screen.queryByText(/Telegram cannot find this chat/)).toBeNull();
});

it("takes a name as typed: \"Test\" becomes \"test\", and the server's words are plain", async () => {
  const posted: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/alerts/channels" && init?.method === "POST") {
        posted.push(JSON.parse(init.body as string));
        const problem = {
          type: "about:blank", title: "Unprocessable Content", status: 422, detail: "Request validation failed",
          errors: [{ loc: ["body", "name"], msg: "String should match pattern '^[a-z0-9][a-z0-9-]{0,62}$'", type: "x" }],
        };
        return Promise.resolve(Response.json(problem, { status: 422, headers: { "content-type": "application/problem+json" } }));
      }
      if (url.startsWith("/api/v1/alerts") || url === "/api/v1/zones") return Promise.resolve(Response.json([]));
      if (url === "/api/v1/topology") {
        return Promise.resolve(Response.json({ generated_at: "", resources: [], relations: [], truncated: false }));
      }
      return Promise.resolve(Response.json({}));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <AlertsPanel />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: /New channel/ }));
  const form = screen.getByRole("form", { name: "New channel" });
  fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "My Phone" } });
  expect(within(form).getByLabelText<HTMLInputElement>("Name").value).toBe("my-phone");
  fireEvent.change(within(form).getByLabelText("Kind"), { target: { value: "telegram" } });
  fireEvent.change(within(form).getByLabelText("Chat id"), { target: { value: "123456789" } });
  fireEvent.change(within(form).getByLabelText("Bot token"), { target: { value: "123456789:" + "a".repeat(35) } });
  fireEvent.submit(form);
  await waitFor(() => {
    expect(posted).toHaveLength(1);
  });
  expect((posted[0] as { name: string }).name).toBe("my-phone");
  expect(
    await within(form).findByText("Use only lowercase letters, digits and dashes, starting with a letter or digit (name)"),
  ).toBeDefined();
});

it("sends the standard alerts to a new channel unless unticked, and offers them to an empty list", async () => {
  const posted: { url: string; body: { name?: string; channel_ids?: string[] } }[] = [];
  const channels: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === "POST" && url.startsWith("/api/v1/alerts/")) {
        posted.push({ url, body: JSON.parse(init.body as string) as { name?: string } });
        return Promise.resolve(Response.json({ id: `id${String(posted.length)}` }, { status: 201 }));
      }
      if (url === "/api/v1/alerts/channels") return Promise.resolve(Response.json(channels));
      if (url.startsWith("/api/v1/alerts") || url === "/api/v1/zones") return Promise.resolve(Response.json([]));
      if (url === "/api/v1/topology") {
        return Promise.resolve(Response.json({ generated_at: "", resources: [], relations: [], truncated: false }));
      }
      return Promise.resolve(Response.json({}));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <AlertsPanel />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Add a channel first.")).toBeDefined();
  fireEvent.click(await screen.findByRole("button", { name: /New channel/ }));
  const form = screen.getByRole("form", { name: "New channel" });
  fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "phone" } });
  fireEvent.change(within(form).getByLabelText("Kind"), { target: { value: "ntfy" } });
  fireEvent.change(within(form).getByLabelText("Topic address"), { target: { value: "https://ntfy.sh/nexus-7f3" } });
  expect(within(form).getByLabelText<HTMLInputElement>(/Send the standard alerts here/).checked).toBe(true);
  fireEvent.submit(form);
  await waitFor(() => {
    expect(posted.map((p) => [p.url, p.body.name])).toEqual([
      ["/api/v1/alerts/channels", "phone"],
      ["/api/v1/alerts/rules", "outages"],
      ["/api/v1/alerts/rules", "sources"],
      ["/api/v1/alerts/rules", "certificates"],
    ]);
  });
  expect(posted[1]?.body.channel_ids).toEqual(["id1"]);
});
