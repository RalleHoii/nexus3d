import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { signedIn } from "../test/session";
import { AccountDialog } from "./AccountDialog";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stub(linked: boolean, calls: string[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      if (url === "/api/v1/account") {
        return Promise.resolve(Response.json({
          username: "otto", role: "operator", zones: null, second_factor: false,
          needs_second_factor: false, sso_name: "Authentik", sso_linked: linked,
        }));  // fmt: skip
      }
      if (url === "/api/v1/account/sso/unlink") return Promise.resolve(new Response(null, { status: 204 }));
      return Promise.resolve(Response.json([]));
    }),
  );
}

it("links single sign-on from the account", async () => {
  stub(false, []);
  render(
    <QueryClientProvider client={signedIn("operator")}>
      <AccountDialog onClose={() => undefined} initialTab="Password" />
    </QueryClientProvider>,
  );
  const link = await screen.findByRole("link", { name: "Link Authentik" });
  expect(link.getAttribute("href")).toBe("/api/v1/auth/oidc/start?link=true");
});

it("unlinks it", async () => {
  const calls: string[] = [];
  stub(true, calls);
  render(
    <QueryClientProvider client={signedIn("operator")}>
      <AccountDialog onClose={() => undefined} initialTab="Password" />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: "Unlink" }));
  await waitFor(() => {
    expect(calls).toContain("POST /api/v1/account/sso/unlink");
  });
});
