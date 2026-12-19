import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Source } from "../api/client";
import { signedIn } from "../test/session";
import { Header } from "./Header";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function sources(count: number, failing: number): Source[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `s${String(i)}`,
    name: `docker-host${String(i).padStart(2, "0")}`,
    kind: "docker",
    capabilities: ["sync_resources"],
    last_sync_at: "2026-10-30T10:00:00Z",
    last_sync_error: i < failing ? "tls" : null,
    last_sync_detail: i < failing ? "certificate rejected: certificate has expired" : null,
    resource_count: 1, managed_by: "console",
  }));
}

function show(list: Source[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url === "/api/v1/sources") return Promise.resolve(Response.json(list));
      if (url.startsWith("/api/v1/simulation") || url.startsWith("/api/v1/rehearsal")) {
        return Promise.resolve(new Response(null, { status: 404 }));
      }
      if (url.startsWith("/api/v1/alerts") || url === "/api/v1/zones" || url.startsWith("/api/v1/incidents")) {
        return Promise.resolve(Response.json([]));
      }
      return Promise.resolve(Response.json({}));
    }),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <Header
        view="list"
        onView={vi.fn()}
        canRender3d
        onAdd={vi.fn()}
        onPalette={vi.fn()}
        onSettings={vi.fn()}
        onAccount={vi.fn()}
        onAlertSettings={null}
      />
    </QueryClientProvider>,
  );
}

it("shows only a quiet dot while every source is read, the list on click", async () => {
  show(sources(30, 0));
  const button = await screen.findByRole("button", { name: "Sources: all 30 read" });
  expect(button.textContent).toBe(""); // no names, no "synced … ago" in the header
  expect(screen.queryByText("docker-host07")).toBeNull();
  fireEvent.click(button);
  const list = within(screen.getByRole("dialog", { name: "Sources" })).getByRole("list", { name: "Sources" });
  expect(within(list).getAllByRole("listitem")).toHaveLength(30);
});

it("names how many cannot be read, those first, with the reason", async () => {
  show(sources(30, 2));
  const button = await screen.findByRole("button", { name: "Sources: 2 of 30 cannot be read" });
  expect(button.textContent).toBe("2 of 30 failing"); // "of 30" only from 1536 px
  fireEvent.click(button);
  const items = within(screen.getByRole("dialog", { name: "Sources" })).getAllByRole("listitem");
  expect(items[0]?.textContent).toContain("docker-host00");
  expect(items[0]?.textContent).toContain("certificate rejected: certificate has expired");
  expect(items[2]?.textContent).toContain("read");
  fireEvent.keyDown(button, { key: "Escape" });
  expect(screen.queryByRole("dialog", { name: "Sources" })).toBeNull();
});

it("leaves out a source without resources, unless it cannot be read (live test 2026-12-19)", async () => {
  const list = sources(3, 0);
  const [base] = sources(1, 0);
  if (!base) throw new Error("no source");
  const empty: Source = { ...base, id: "e", name: "inventory", kind: "manual", resource_count: 0 };
  const broken: Source = { ...base, id: "b", name: "docker-gone", resource_count: 0, last_sync_error: "unreachable" };
  show([...list, empty, broken]);
  const button = await screen.findByRole("button", { name: "Sources: 1 of 4 cannot be read" });
  fireEvent.click(button);
  const names = within(screen.getByRole("list", { name: "Sources" })).getAllByRole("listitem").map((li) => li.textContent);
  expect(names.some((n) => n.includes("inventory"))).toBe(false);
  expect(names.some((n) => n.includes("docker-gone"))).toBe(true);
});
