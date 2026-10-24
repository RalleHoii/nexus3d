import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ConsoleSettings } from "../api/client";
import { signedIn } from "../test/session";
import { AiPanel } from "./AiPanel";

const settings: ConsoleSettings = {
  demo: { enabled: true, pinned: false },
  sources: [],
  file_sources: [],
  assistant: {
    provider: "anthropic",
    model: "m1",
    base_url: null,
    effort: "high",
    preset: null,
    require_zdr: false,
    api_key_set: true,
    pinned: false,
    active: true,
  },
  shadowed_sources: [],
  proxy: { behind_proxy: false, pinned: false, detected: false },
  onboarding_done: true,
  revision: "r1",
  require_2fa_admins: false,
  require_2fa_pinned: false,
  ai: { enabled: true, pinned: false },
  appearance: { theme_default: null },
};

let calls: { url: string; body: unknown }[];

beforeEach(() => {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, body });
      return Promise.resolve(Response.json({ ...settings, ai: { enabled: false, pinned: false } }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(value: ConsoleSettings) {
  render(
    <QueryClientProvider client={signedIn()}>
      <AiPanel settings={value} submitLabel="Save" />
    </QueryClientProvider>,
  );
}

describe("Settings → AI (ADR 0026)", () => {
  it("switches AI off for the whole console", async () => {
    show(settings);
    expect(screen.getByRole("radiogroup", { name: "Provider" })).toBeDefined();
    const ai = screen.getByRole("region", { name: "AI in this console" });
    fireEvent.click(within(ai).getByLabelText(/Hide everything AI/));
    fireEvent.click(within(ai).getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/settings/ai")?.body).toEqual({ enabled: false });
    });
  });

  it("hides the provider while AI is off, and shows a switch fixed by the operator", () => {
    show({ ...settings, ai: { enabled: false, pinned: true } });
    expect(screen.queryByRole("radiogroup", { name: "Provider" })).toBeNull();
    expect(screen.getByText(/NEXUS3D_AI_ENABLED/)).toBeDefined();
  });

  it("tests the connection and shows the provider's reason as text", async () => {
    vi.mocked(fetch).mockImplementation((url: string | URL | Request) => {
      if (url === "/api/v1/settings/assistant/test") {
        return Promise.resolve(
          Response.json({
            ok: false,
            failure: "payment_required",
            detail: "HTTP 402: This request requires more credits, or <b>fewer</b> max_tokens.",
            model: "openai/gpt-test",
            endpoint: "openrouter.ai",
            seconds: 0.4,
            input_tokens: 0,
            output_tokens: 0,
          }),
        );
      }
      return Promise.resolve(Response.json(settings));
    });
    show(settings);
    fireEvent.click(screen.getByRole("button", { name: "Test the connection" }));
    expect(await screen.findByText(/Does not work: the provider wants credits or payment/)).toBeDefined();
    const detail = screen.getByText(/HTTP 402: This request requires more credits/);
    expect(detail.textContent).toContain("<b>fewer</b>");
    expect(detail.querySelector("b")).toBeNull();
  });

  it("offers the test only for a provider in use", () => {
    show({ ...settings, assistant: { ...settings.assistant, provider: "none", active: false } });
    expect(screen.queryByRole("button", { name: "Test the connection" })).toBeNull();
  });
});

describe("instructions for the assistant", () => {
  it("saves the administrators' notes, and none when emptied", async () => {
    show({ ...settings, ai: { enabled: true, pinned: false, notes: "Shop first." } });
    const box = screen.getByRole("textbox", { name: /Notes/ });
    expect((box as HTMLTextAreaElement).value).toBe("Shop first.");
    fireEvent.change(box, { target: { value: "  Host names: site-role-nn.\nShop first.  " } });
    fireEvent.click(screen.getByRole("button", { name: "Save instructions" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/api/v1/settings/ai/notes")?.body).toEqual({
        notes: "Host names: site-role-nn.\nShop first.",
      });
    });
    fireEvent.change(box, { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: "Save instructions" }));
    await waitFor(() => {
      expect(calls.filter((c) => c.url === "/api/v1/settings/ai/notes").at(-1)?.body).toEqual({ notes: null });
    });
  });
});
