import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { UpdateStatus } from "../api/client";
import { signedIn } from "../test/session";
import { UpdateNote, UpdatesSection } from "./Updates";

const off: UpdateStatus = {
  enabled: false, pinned: false, current: "0.1.0", latest: null, newer: false, url: null, checked_at: null, failed: false,
};
const out: UpdateStatus = {
  ...off, enabled: true, latest: "0.2.0", newer: true, url: "https://github.com/RalleHoii/nexus3d/releases/tag/v0.2.0",
  checked_at: "2026-01-15T12:00:00Z",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stub(status: UpdateStatus, puts: unknown[] = []) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/updates" && init?.method === "PUT") {
        puts.push(JSON.parse(init.body as string));
        return Promise.resolve(Response.json(out));
      }
      if (url === "/api/v1/updates") return Promise.resolve(Response.json(status));
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
}

it("switches the check on and says what it found", async () => {
  const puts: unknown[] = [];
  stub(off, puts);
  render(
    <QueryClientProvider client={signedIn("admin")}>
      <UpdatesSection />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByLabelText(/Tell administrators when a newer version is out/));
  await waitFor(() => {
    expect(puts).toEqual([{ enabled: true }]);
  });
  expect(await screen.findByText(/Version 0.2.0 is out/)).toBeDefined();
});

it("links to the release in the header only for this repository's pages", async () => {
  stub(out);
  const { unmount } = render(
    <QueryClientProvider client={signedIn("admin")}>
      <UpdateNote />
    </QueryClientProvider>,
  );
  const link = await screen.findByRole("link", { name: "0.2.0 is out" });
  expect(link.getAttribute("href")).toBe(out.url);
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  unmount();
  stub({ ...out, url: "https://evil.example/x" });
  render(
    <QueryClientProvider client={signedIn("admin")}>
      <UpdateNote />
    </QueryClientProvider>,
  );
  await waitFor(() => {
    expect(vi.mocked(fetch)).toHaveBeenCalled();
  });
  expect(screen.queryByRole("link")).toBeNull();
});
