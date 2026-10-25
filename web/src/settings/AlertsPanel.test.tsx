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
