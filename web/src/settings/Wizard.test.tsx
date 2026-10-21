import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings } from "../api/client";
import { Onboarding } from "./Onboarding";

const fresh: ConsoleSettings = {
  demo: { enabled: true, pinned: false },
  sources: [],
  file_sources: [],
  assistant: {
    provider: "none",
    model: null,
    base_url: null,
    effort: "high",
    api_key_set: false,
    pinned: false,
    active: false,
  },
  shadowed_sources: [],
  proxy: { behind_proxy: false, pinned: false, detected: true },
  onboarding_done: false,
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
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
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
  it("walks through the steps and saves each one", async () => {
    const calls = stub(fresh);
    renderOnboarding();

    expect(await screen.findByRole("heading", { name: "Welcome" })).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("heading", { name: "Demo" })).toBeDefined();
    fireEvent.click(screen.getByLabelText("Only my own infrastructure"));
    fireEvent.click(screen.getByRole("button", { name: "Save and continue" }));
    expect(await screen.findByRole("heading", { name: "Websites and services" })).toBeDefined();
    expect(calls.find((c) => c.url === "/api/v1/settings/demo")?.body).toEqual({ enabled: false });

    fireEvent.change(screen.getByLabelText("Address 1"), {
      target: { value: "https://shop.example/health" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save and check" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/settings/sources")).toBe(true);
    });
    expect(calls.find((c) => c.url === "/api/v1/settings/sources")?.body).toEqual({
      sources: [
        {
          kind: "probe",
          name: "websites",
          zone: "websites",
          endpoints: [
            { name: "shop.example/health", url: "https://shop.example/health", expect_status: [] },
          ],
        },
      ],
    });
    expect(await screen.findByRole("list", { name: "Check results" })).toBeDefined();
  });

  it("preselects the proxy when the request came through one", async () => {
    stub(fresh);
    renderOnboarding();

    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    await screen.findByRole("heading", { name: "Demo" });
    for (let i = 0; i < 5; i += 1) fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText("This page reached Nexus3d through a proxy.")).toBeDefined();
    const trusted = screen.getByLabelText(/only through a reverse proxy/);
    expect((trusted as HTMLInputElement).checked).toBe(true);
  });

  it("never sends an empty API key and shows settings fixed by the server", async () => {
    const calls = stub({
      ...fresh,
      assistant: { ...fresh.assistant, provider: "anthropic", api_key_set: true },
      demo: { enabled: true, pinned: true },
    });
    renderOnboarding();

    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    expect(await screen.findByText(/Fixed by the server's configuration \(NEXUS3D_DEMO\)/)).toBeDefined();
    for (let i = 0; i < 4; i += 1) fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByPlaceholderText("Stored. Enter a new key to replace it.")).toBeDefined();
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
