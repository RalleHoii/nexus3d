import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AssistantInfo, Chat, ChatMessage, Evidence } from "../api/client";
import type { Role } from "../api/client";
import { signedIn } from "../test/session";
import { useAiHidden } from "../api/queries";
import { ChatPanel } from "./ChatPanel";
import { segments } from "./segments";

const assistant: AssistantInfo = {
  enabled: true,
  provider: "anthropic",
  endpoint: "api.anthropic.com",
  model: "m1",
  sends: [],
  zero_retention: false,
  switched_off: false,
};

function stoppedChat(): Chat {
  const asked = chat(false);
  return { ...asked, messages: [asked.messages[0] as ChatMessage, message({ id: "a1", state: "failed", failure: "stopped" })] };
}

function message(over: Partial<ChatMessage>): ChatMessage {
  return {
    id: "m",
    role: "assistant",
    state: "done",
    text: "",
    failure: null,
    resources: [],
    evidence: [],
    follow_ups: [],
    model: "m1",
    input_tokens: 0,
    output_tokens: 0,
    tool_calls: 0,
    ...over,
  };
}

const answer = message({
  id: "a1",
  text: "R3 restarted at 09:12 <b>after</b> R7 ran out of memory.",
  resources: [{ ref: "R3", id: "res-3", name: "traefik" }],
  evidence: [{ ref: "E1", id: "ev-1", tool: "read_logs", resource_name: "traefik" }],
  follow_ups: ["What depends on traefik?"],
  input_tokens: 1200,
  output_tokens: 80,
  tool_calls: 1,
});

const evidence: Evidence = {
  id: "ev-1",
  tool: "read_logs",
  resource_id: "res-3",
  resource_name: "traefik",
  source: "demo",
  observed_at: null,
  collected_at: "2026-01-15T12:00:00Z",
  content: { lines: [] },
  content_sha256: "x",
  truncated: false,
  redactions: 0,
};

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let info: AssistantInfo;
let polls: number;
/** The answer keeps thinking until it is stopped. */
let slow = false;
let stopped = false;

function chat(thinking: boolean): Chat {
  const question = message({ id: "q1", role: "user", text: "Why is the shop slow?" });
  return {
    id: "c1",
    title: "Why is the shop slow?",
    thinking,
    messages: [question, thinking ? message({ id: "a1", state: "thinking" }) : answer],
  };
}

beforeEach(() => {
  calls = [];
  info = assistant;
  polls = 0;
  slow = false;
  stopped = false;
  window.localStorage.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      const json = (value: unknown, status = 200) => Promise.resolve(Response.json(value, { status }));
      if (url === "/api/v1/diagnoses/assistant") return json(info);
      if (url === "/api/v1/chats" && method === "GET") return json([]);
      if (url === "/api/v1/chats" && method === "POST") return json(chat(true), 201);
      if (url === "/api/v1/chats/c1") {
        polls += 1;
        if (stopped) return json(stoppedChat());
        return json(chat(slow || polls < 2));
      }
      if (url === "/api/v1/chats/c1/evidence/ev-1") return json(evidence);
      if (url === "/api/v1/chats/c1/stop" && method === "POST") {
        stopped = true;
        return json(stoppedChat());
      }
      return json({}, 404);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(role: Role = "operator", onSetup: (() => void) | null = null) {
  const onSelect = vi.fn();
  render(
    <QueryClientProvider client={signedIn(role)}>
      <ChatPanel onClose={() => undefined} onSelectResource={onSelect} onSetup={onSetup} />
    </QueryClientProvider>,
  );
  return onSelect;
}

describe("answers as text and links", () => {
  it("links only the references the answer lists; markup stays text", () => {
    expect(segments(answer)).toEqual([
      { ref: "R3", id: "res-3", name: "traefik" },
      { text: " restarted at 09:12 <b>after</b> R7 ran out of memory." },
    ]);
  });
});

describe("the assistant panel (ADR 0026)", () => {
  it("says where questions go before anything is sent", async () => {
    show();
    expect(await screen.findByText(/api\.anthropic\.com/)).toBeDefined();
    expect(screen.getByText(/names, types, zones and status of the resources you can see/)).toBeDefined();
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
  });

  it("stops an answer in progress", async () => {
    slow = true;
    show();
    const input = await screen.findByLabelText("Question");
    fireEvent.change(input, { target: { value: "Why is the shop slow?" } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/api/v1/chats/c1/stop" && c.method === "POST")).toBe(true);
    });
    expect(await screen.findByText(/you stopped it/)).toBeDefined();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("asks, waits, and shows the answer with links, evidence and suggestions", async () => {
    const onSelect = show();
    const input = await screen.findByLabelText("Question");
    fireEvent.change(input, { target: { value: "Why is the shop slow?" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText(/Thinking/)).toBeDefined();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ question: "Why is the shop slow?" });

    const messages = await screen.findByRole("list", { name: "Messages" }, { timeout: 3000 });
    await waitFor(() => {
      expect(within(messages).getByRole("button", { name: "traefik" })).toBeDefined();
    }, { timeout: 3000 });
    // The model's markup is shown as typed, never rendered.
    expect(within(messages).getByText(/<b>after<\/b> R7 ran out of memory/)).toBeDefined();
    expect(messages.querySelector("b")).toBeNull();
    expect(within(messages).getByText(/1,280 tokens · 1 check/)).toBeDefined();

    fireEvent.click(within(messages).getByRole("button", { name: "traefik" }));
    expect(onSelect).toHaveBeenCalledWith("res-3");

    fireEvent.click(within(messages).getByRole("button", { name: "read_logs · traefik" }));
    expect(await screen.findByRole("dialog", { name: "Evidence read_logs" })).toBeDefined();
    fireEvent.keyDown(screen.getByRole("dialog", { name: "Evidence read_logs" }), { key: "Escape" });

    fireEvent.click(within(messages).getByRole("button", { name: "What depends on traefik?" }));
    expect(screen.getByLabelText<HTMLTextAreaElement>("Question").value).toBe("What depends on traefik?");
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1); // a suggestion asks nothing by itself
    expect(window.localStorage.getItem("nexus3d.chat")).toBe("c1");
  });

  it("shows a failed answer in words", async () => {
    window.localStorage.setItem("nexus3d.chat", "c2");
    vi.mocked(fetch).mockImplementation((url: string | URL | Request) => {
      if (url === "/api/v1/diagnoses/assistant") return Promise.resolve(Response.json(info));
      if (url === "/api/v1/chats") return Promise.resolve(Response.json([]));
      const failed = message({ id: "a2", state: "failed", failure: "rate_limited" });
      return Promise.resolve(Response.json({ id: "c2", title: "x", thinking: false, messages: [failed] }));
    });
    show();
    expect(await screen.findByText(/No answer: the provider limits requests/)).toBeDefined();
  });

  it("without a provider, administrators are led to the settings", async () => {
    info = { ...assistant, enabled: false, endpoint: null, model: null };
    const onSetup = vi.fn();
    show("admin", onSetup);
    fireEvent.click(await screen.findByRole("button", { name: "Set up an AI provider" }));
    expect(onSetup).toHaveBeenCalled();
    expect(screen.queryByLabelText("Question")).toBeNull();
  });

  it("viewers read why they cannot ask", async () => {
    show("viewer");
    expect(await screen.findByText(/asked by operators and administrators/)).toBeDefined();
    expect(screen.queryByLabelText("Question")).toBeNull();
    expect(calls.some((c) => c.url.startsWith("/api/v1/chats"))).toBe(false);
  });

  it("announces the answer to screen readers when it arrives (review)", async () => {
    show();
    const input = await screen.findByLabelText("Question");
    fireEvent.change(input, { target: { value: "Why is the shop slow?" } });
    fireEvent.keyDown(input, { key: "Enter" });
    const messages = await screen.findByRole("list", { name: "Messages" }, { timeout: 3000 });
    await waitFor(() => {
      expect(within(messages).getByRole("button", { name: "traefik" })).toBeDefined();
    }, { timeout: 3000 });
    expect(messages.getAttribute("aria-live")).toBe("polite");
  });
});

function Probe() {
  return <p>{useAiHidden() ? "hidden" : "AI shown"}</p>;
}

describe("whether AI is shown (review)", () => {
  it("shows nothing of AI until the server has said whether it is on", async () => {
    let answer: (r: Response) => void = () => undefined;
    vi.mocked(fetch).mockImplementation(
      () =>
        new Promise<Response>((r) => {
          answer = r;
        }),
    );
    render(
      <QueryClientProvider client={signedIn("operator")}>
        <Probe />
      </QueryClientProvider>,
    );
    expect(screen.getByText("hidden")).toBeDefined();
    answer(Response.json(assistant));
    expect(await screen.findByText("AI shown")).toBeDefined();
  });
});
