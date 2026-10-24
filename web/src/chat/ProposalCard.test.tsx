import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Proposal } from "../api/client";
import { signedIn } from "../test/session";
import { ProposalCard } from "./ProposalCard";

const open: Proposal = {
  id: "p1",
  state: "open",
  stale: false,
  model: "m1",
  input_tokens: 10,
  output_tokens: 5,
  kept: [],
  notes: ["<b>Assumed</b> it runs Docker."],
  operations: [
    { op: {}, label: "New host nas-01 in lab, checked at http://192.0.2.50/", accepted: true, reason: null, notes: [] },
    { op: {}, label: "Move redis to nowhere", accepted: false, reason: "discovered resources are not changed", notes: [] },
  ],
};

let calls: { url: string; method: string }[];
let served: Proposal;
let refuse: boolean;

beforeEach(() => {
  calls = [];
  served = open;
  refuse = false;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method });
      if (url.endsWith("/apply") && refuse) {
        served = { ...open, stale: true };
        return Promise.resolve(Response.json({ detail: "The inventory changed since the preview: ask again" }, { status: 409 }));
      }
      if (url.endsWith("/apply")) return Promise.resolve(Response.json({ ...open, state: "applied" }));
      if (url.endsWith("/undo")) return Promise.resolve(Response.json({ ...open, state: "undone" }));
      return Promise.resolve(Response.json(served));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show() {
  render(
    <QueryClientProvider client={signedIn("operator")}>
      <ProposalCard proposalId="p1" />
    </QueryClientProvider>,
  );
}

describe("changes the assistant proposes (ADR 0026, ADR 0024)", () => {
  it("shows what is accepted and refused, the notes as text, and applies only on request", async () => {
    show();
    expect(await screen.findByText("Proposed changes · 1 of 2 accepted")).toBeDefined();
    expect(screen.getByText(/Refused: discovered resources are not changed/)).toBeDefined();
    expect(screen.getByText("<b>Assumed</b> it runs Docker.")).toBeDefined();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Apply 1 change" }));
    expect(await screen.findByText("Applied.")).toBeDefined();
    expect(calls.some((c) => c.url === "/api/v1/proposals/p1/apply" && c.method === "POST")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Taken back.")).toBeDefined();
  });

  it("asks to ask again when the inventory changed since", async () => {
    served = { ...open, stale: true };
    show();
    expect(await screen.findByText(/The inventory changed since/)).toBeDefined();
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /^Apply/ })).toBeNull();
    });
  });

  it("shows the proposal as it is now when applying is refused", async () => {
    refuse = true;
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Apply 1 change" }));
    expect(await screen.findByRole("alert")).toBeDefined();
    expect(await screen.findByText(/The inventory changed since, or the proposal/)).toBeDefined();
    expect(screen.queryByRole("button", { name: /^Apply/ })).toBeNull();
  });
});
