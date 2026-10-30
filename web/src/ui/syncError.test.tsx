import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { SourceCheck } from "../settings/panels";
import { signedIn } from "../test/session";
import { syncHint } from "./syncError";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("says what a failed read means and what to check", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(
        Response.json([
          { id: "s1", name: "pve", kind: "proxmox", capabilities: [], last_sync_at: null, last_sync_error: "auth", managed_by: "console" },
        ]),
      ),
    ),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <SourceCheck name="pve" />
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/pve: could not be read \(auth\): refused: check the token/)).toBeTruthy();
});

it("has a hint for every code", () => {
  for (const code of ["unreachable", "timeout", "auth", "unsupported", "invalid_data", "internal"] as const) {
    expect(syncHint(code).length).toBeGreaterThan(10);
  }
  expect(syncHint("invalid_data")).toMatch(/API itself/);
});

it("names a refused certificate apart from an unreachable server, with the library's reason", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(
        Response.json([
          {
            id: "s1", name: "pve", kind: "proxmox", capabilities: [], last_sync_at: null, last_sync_error: "tls",
            last_sync_detail: "certificate rejected: CA cert does not include key usage extension", managed_by: "console",
          },
        ]),
      ),
    ),
  );
  render(
    <QueryClientProvider client={signedIn()}>
      <SourceCheck name="pve" />
    </QueryClientProvider>,
  );
  const shown = await screen.findByText(/pve: could not be read \(tls\)/);
  expect(shown.textContent).toContain("certificate rejected: CA cert does not include key usage extension;");
  expect(shown.textContent).toContain("/etc/pve/pve-root-ca.pem");
  expect(syncHint("tls")).not.toBe(syncHint("unreachable"));
});
