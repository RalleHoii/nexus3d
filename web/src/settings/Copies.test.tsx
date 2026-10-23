import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BackupStatus } from "../api/client";
import { signedIn } from "../test/session";
import { every, size } from "./copies";
import { DatabaseCopies } from "./DatabaseCopies";

const base: BackupStatus = {
  available: true,
  database: "/data/nexus3d.db",
  database_bytes: 2_500_000,
  directory: "/data/backups",
  interval_hours: 24,
  keep: 7,
  pinned: false,
  intervals: [0, 6, 12, 24, 48, 168],
  copies: [{ name: "nexus3d-20260115T120000Z.db", at: "2026-01-15T12:00:00Z", bytes: 900_000 }],
  last_at: null,
  last_error: null,
};

type Call = { url: string; method: string; body: unknown };
let calls: Call[];
let status: BackupStatus;

beforeEach(() => {
  calls = [];
  status = base;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method, body });
      if (url === "/api/v1/backups/settings") {
        const update = body as { interval_hours: number; keep: number; directory: string | null };
        status = { ...status, ...update, directory: update.directory ?? "/data/backups" };
      }
      if (url === "/api/v1/backups" && method === "POST") status = { ...status, last_at: "2026-01-15T12:00:00Z" };
      return Promise.resolve(Response.json(status));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show() {
  render(
    <QueryClientProvider client={signedIn("admin")}>
      <DatabaseCopies />
    </QueryClientProvider>,
  );
}

describe("copies of the database", () => {
  it("names the one database and its copies, which stay in their folder", async () => {
    show();
    expect(await screen.findByText("/data/nexus3d.db")).toBeDefined();
    const list = screen.getByRole("list", { name: "Copies" });
    expect(within(list).getByText("nexus3d-20260115T120000Z.db")).toBeDefined();
    expect(within(list).queryByRole("link")).toBeNull();
    expect(screen.getByText(/restore \/data\/backups\/<copy>/)).toBeDefined();
  });

  it("sets how often, how many and where", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Copy automatically"), { target: { value: "6" } });
    fireEvent.change(screen.getByLabelText("Keep the newest"), { target: { value: "14" } });
    fireEvent.change(screen.getByLabelText("Folder"), { target: { value: "/backups" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ interval_hours: 6, keep: 14, directory: "/backups" });
    });
    expect(await screen.findByText("Saved")).toBeDefined(); // the form stays, with its answer
  });

  it("refuses a count out of range before asking the server", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Keep the newest"), { target: { value: "0" } });
    expect(screen.getByRole("button", { name: "Save" })).toHaveProperty("disabled", true);
  });

  it("copies on request and says when", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Copy now" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toMatch(/^Last copy/);
    });
  });

  it("shows what the operator fixed instead of a form", async () => {
    status = { ...base, pinned: true, interval_hours: 12 };
    show();
    expect(await screen.findByText(/Fixed by the server's configuration/)).toBeDefined();
    expect(screen.queryByLabelText("Copy automatically")).toBeNull();
    expect(screen.getByText(/Every 12 hours, the newest 7 kept/)).toBeDefined();
  });
});

describe("the words for it", () => {
  it("says intervals and sizes plainly", () => {
    expect([0, 6, 24, 48, 168].map(every)).toEqual(["Off", "Every 6 hours", "Every day", "Every 2 days", "Every week"]);
    expect([512, 2048, 2_500_000].map(size)).toEqual(["512 B", "2 KB", "2.4 MB"]);
  });
});
