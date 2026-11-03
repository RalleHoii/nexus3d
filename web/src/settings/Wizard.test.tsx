import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings } from "../api/client";
import { Onboarding } from "./Onboarding";
import { signedIn } from "../test/session";

const fresh: ConsoleSettings = {
  demo: { enabled: true, pinned: false },
  sources: [],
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
  proxy: { behind_proxy: false, pinned: false, detected: true },
  onboarding_done: false,
  revision: "r1",
  require_2fa_admins: false,
  require_2fa_pinned: false,
  ai: { enabled: true, pinned: false },
  appearance: { theme_default: null },
};

type Call = { url: string; method: string; body: unknown };

function stub(settings: ConsoleSettings) {
  const calls: Call[] = [];
  let current = settings;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      if (url === "/api/v1/settings/onboarding") current = { ...current, onboarding_done: true };
      if (url === "/api/v1/inventory/websites") {
        const site = { name: "shop.example/health", url: (body as { url: string }).url };
        current = { ...current, sources: [...current.sources, { kind: "probe", confirm_after: 2, name: "websites", zone: "websites", endpoints: [site] }] };
        return Promise.resolve(Response.json({ source: "websites", endpoint: site }, { status: 201 }));
      }
      if (url === "/api/v1/inventory/manual") {
        return Promise.resolve(Response.json({ source: "inventory", resource: (body as { resource: unknown }).resource }, { status: 201 }));
      }
      if (url.startsWith("/api/v1/settings")) return Promise.resolve(Response.json(current));
      if (url === "/api/v1/sources") return Promise.resolve(Response.json([]));
      if (url === "/api/v1/topology") {
        return Promise.resolve(
          Response.json({ generated_at: "", resources: [], relations: [], truncated: false }),
        );
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
  return calls;
}

function renderOnboarding() {
  const client = signedIn();
  render(
    <QueryClientProvider client={client}>
      <Onboarding>
        <p>console</p>
      </Onboarding>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("setup assistant", () => {
  it("takes four steps and saves as things are entered", async () => {
    const calls = stub(fresh);
    renderOnboarding();

    expect(await screen.findByRole("heading", { name: "Welcome" })).toBeDefined();
    expect(screen.getByRole("list", { name: "Setup steps" }).children).toHaveLength(4);
    fireEvent.click(screen.getByLabelText(/Show the demo/));
    await waitFor(() => {
      // saved at once: also when the step is left with "Next"
      expect(calls.find((c) => c.url === "/api/v1/settings/demo")?.body).toEqual({ enabled: false });
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: "What should Nexus3d watch?" })).toBeDefined();
    expect(calls.find((c) => c.url === "/api/v1/settings/demo")?.body).toEqual({ enabled: false });

    fireEvent.change(screen.getByLabelText("Website address"), { target: { value: "https://shop.example/health" } });
    fireEvent.click(screen.getByRole("button", { name: "Add website" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/inventory/websites")?.body).toEqual({ url: "https://shop.example/health" });
    });
    expect(await screen.findByRole("list", { name: "Check results" })).toBeDefined();

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "router" } });
    fireEvent.change(screen.getByLabelText("Address"), { target: { value: "192.0.2.1:443" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/inventory/manual")?.body).toEqual({
        resource: { name: "router", type: "device", check: { kind: "tcp", host: "192.0.2.1", port: 443 }, depends_on: [], attributes: {} },
      });
    });

    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: "AI (optional)" })).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Skip AI" }));
    expect(await screen.findByRole("heading", { name: "Ready" })).toBeDefined();
    expect(screen.getByText(/watches 1 website/)).toBeDefined();
  });

  it("offers No AI first, which switches every AI element off (ADR 0026)", async () => {
    const calls = stub(fresh);
    renderOnboarding();
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await screen.findByRole("heading", { name: "What should Nexus3d watch?" });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByLabelText(/^No AI/)).toHaveProperty("checked", true);
    expect(screen.queryByRole("radiogroup", { name: "Provider" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Continue without AI" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/settings/ai")?.body).toEqual({ enabled: false });
    });
    expect(await screen.findByRole("heading", { name: "Ready" })).toBeDefined();

    // Choosing an assistant shows the providers instead.
    cleanup();
    stub(fresh);
    renderOnboarding();
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await screen.findByRole("heading", { name: "What should Nexus3d watch?" });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByLabelText(/^Use an AI assistant/));
    expect(screen.getByRole("radiogroup", { name: "Provider" })).toBeDefined();
  });

  it("does not ask for a provider when the operator switched AI off (review)", async () => {
    stub({ ...fresh, ai: { enabled: false, pinned: true } });
    renderOnboarding();
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await screen.findByRole("heading", { name: "What should Nexus3d watch?" });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText(/switched off by the server's configuration/)).toBeDefined();
    expect(screen.queryByRole("radiogroup", { name: "Provider" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Skip AI" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: "Ready" })).toBeDefined();
  });

  it("asks at the end to trust the proxy the request came through", async () => {
    const calls = stub(fresh);
    renderOnboarding();

    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await screen.findByRole("heading", { name: "What should Nexus3d watch?" });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Skip AI" }));

    expect(await screen.findByText("This page reached Nexus3d through a reverse proxy.")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Trust the proxy" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/settings/proxy")?.body).toEqual({ behind_proxy: true });
    });
  });

  it("never sends an empty API key and shows settings fixed by the server", async () => {
    const calls = stub({
      ...fresh,
      assistant: { ...fresh.assistant, provider: "anthropic", api_key_set: true },
      demo: { enabled: true, pinned: true },
    });
    renderOnboarding();

    expect(await screen.findByText(/Fixed by the server's configuration \(NEXUS3D_DEMO\)/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(calls.some((c) => c.url === "/api/v1/settings/demo")).toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: "Next" }));
    expect(await screen.findByPlaceholderText("Stored. Enter a new key to replace it.")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Save and continue" }));

    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/assistant")).toBe(true);
    });
    const body = calls.find((c) => c.url === "/api/v1/settings/assistant")?.body as Record<string, unknown>;
    expect(body.api_key).toBeNull();
    expect(body.remove_api_key).toBe(false);
  });

  it("can be skipped and then shows the console", async () => {
    const calls = stub(fresh);
    renderOnboarding();

    fireEvent.click(await screen.findByRole("button", { name: "Skip setup" }));

    expect(await screen.findByText("console")).toBeDefined();
    expect(calls.find((c) => c.url === "/api/v1/settings/onboarding")?.body).toEqual({ done: true });
  });
});
