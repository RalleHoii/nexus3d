import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AssistantInfo, Proposal } from "../api/client";
import { signedIn } from "../test/session";
import { DescribeForm } from "./DescribeForm";
import { ToastProvider } from "./Toasts";

const assistant: AssistantInfo = {
  enabled: true,
  provider: "openai-compatible",
  endpoint: "https://llm.example.net/v1",
  model: "m1",
  sends: [],
  zero_retention: false,
  switched_off: false,
};

const proposal: Proposal = {
  id: "p1",
  state: "open",
  stale: false,
  model: "m1",
  input_tokens: 812,
  output_tokens: 140,
  kept: [],
  notes: ["<b>Assumed</b> vm1 runs Docker."],
  operations: [
    { op: {}, label: "New zone basement", accepted: true, reason: null, notes: [] },
    {
      op: {},
      label: "New host pve in basement",
      accepted: true,
      reason: null,
      notes: ["Address 'https://evil.example/' is not in your description: left out."],
    },
    { op: {}, label: "Move postgres to nowhere", accepted: false, reason: "'postgres' is not declared by hand", notes: [] },
  ],
};

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let info: AssistantInfo;
let applyStatus: number;
let kept: string[];

beforeEach(() => {
  calls = [];
  info = assistant;
  applyStatus = 200;
  kept = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      const json = (value: unknown, status = 200) => Promise.resolve(Response.json(value, { status }));
      if (url === "/api/v1/diagnoses/assistant") return json(info);
      if (url === "/api/v1/proposals" && method === "POST") return json(proposal, 201);
      if (url === "/api/v1/proposals/p1/apply") {
        return applyStatus === 200
          ? json({ ...proposal, state: "applied" })
          : Promise.resolve(
              new Response(JSON.stringify({ detail: "The inventory changed since the preview: ask again" }), {
                status: applyStatus,
                headers: { "content-type": "application/problem+json" },
              }),
            );
      }
      if (url === "/api/v1/proposals/p1/undo") return json({ ...proposal, state: "undone", kept });
      return json({}, 404);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(onApplied = vi.fn()) {
  render(
    <QueryClientProvider client={signedIn("operator")}>
      <ToastProvider>
        <DescribeForm onCancel={() => undefined} onApplied={onApplied} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return onApplied;
}

async function ask() {
  fireEvent.change(await screen.findByLabelText("Describe what to add"), { target: { value: "A host pve in the basement." } });
  fireEvent.click(screen.getByRole("button", { name: "Get a proposal" }));
  return screen.findByRole("region", { name: "Proposal" });
}

describe("describing what to add (2d)", () => {
  it("says where the description goes before anything is sent", async () => {
    show();
    expect(await screen.findByText(/llm\.example\.net/)).toBeDefined();
    expect(screen.getByText(/names, types and zones of the resources you can see/)).toBeDefined();
    expect(screen.getByRole("button", { name: "Get a proposal" })).toHaveProperty("disabled", true);
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
  });

  it("explains what is missing without an assistant", async () => {
    info = { ...assistant, enabled: false, endpoint: null, model: null };
    show();
    expect(await screen.findByText(/this needs an AI assistant/)).toBeDefined();
    expect(screen.queryByLabelText("Describe what to add")).toBeNull();
  });

  it("previews what is accepted, what is refused and why, and the model's remarks as text", async () => {
    show();
    const preview = await ask();
    expect(calls.find((c) => c.url === "/api/v1/proposals")?.body).toEqual({ description: "A host pve in the basement." });
    expect(within(preview).getByText(/2 of 3 can be applied/)).toBeDefined();
    expect(within(preview).getByText(/Refused: 'postgres' is not declared by hand/)).toBeDefined();
    expect(within(preview).getByText(/is not in your description: left out/)).toBeDefined();
    // Untrusted text stays text.
    expect(within(preview).getByText("<b>Assumed</b> vm1 runs Docker.")).toBeDefined();
    expect(preview.querySelector("b")).toBeNull();
    expect(within(preview).getByText(/812 tokens in, 140 out/)).toBeDefined();
    expect(screen.getByRole("button", { name: "Apply 2 changes" })).toBeDefined();
    expect(calls.some((c) => c.url.endsWith("/apply"))).toBe(false);
  });

  it("applies the proposal with Undo", async () => {
    const onApplied = show();
    await ask();
    fireEvent.click(screen.getByRole("button", { name: "Apply 2 changes" }));
    await waitFor(() => {
      expect(onApplied).toHaveBeenCalled();
    });
    expect(await screen.findByText("Applied the proposal: 2 changes")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Took the proposal back")).toBeDefined();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.url)).toEqual([
      "/api/v1/proposals",
      "/api/v1/proposals/p1/apply",
      "/api/v1/proposals/p1/undo",
    ]);
  });

  it("keeps the preview and says why when applying is refused", async () => {
    applyStatus = 409;
    const onApplied = show();
    await ask();
    fireEvent.click(screen.getByRole("button", { name: "Apply 2 changes" }));
    expect(await screen.findByText("The inventory changed since the preview: ask again")).toBeDefined();
    expect(onApplied).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Ask again" })).toBeDefined();
  });
});

describe("taking a proposal back (2d review)", () => {
  it("says what stayed because it changed since or is still needed", async () => {
    kept = ["pve"];
    show();
    await ask();
    fireEvent.click(screen.getByRole("button", { name: "Apply 2 changes" }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Took the proposal back; kept pve: changed since or still needed")).toBeDefined();
  });
});
