import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SessionInfo } from "../api/client";
import { AuthGate } from "./AuthGate";

const signedOut: SessionInfo = {
  authenticated: false,
  username: null,
  csrf_token: null,
  setup_required: false,
  setup_token_required: true,
  setup_open_seconds: 0,
  pending_second_factor: false,
  needs_second_factor: false,
  portal_refused: false,
  via_portal: false,
  sso_name: null,
};

function renderGate() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AuthGate>
        <p>console</p>
      </AuthGate>
    </QueryClientProvider>,
  );
}

function stub(routes: Record<string, () => Response>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const route = routes[url];
      return Promise.resolve(route ? route() : new Response(null, { status: 404 }));
    }),
  );
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AuthGate", () => {
  it("asks for the setup token once the setup window has closed", async () => {
    stub({ "/api/v1/auth/session": () => Response.json({ ...signedOut, setup_required: true }) });
    renderGate();

    expect(await screen.findByRole("heading", { name: "Welcome to Nexus3d" })).toBeDefined();
    expect(screen.getByLabelText("Setup token")).toBeDefined();
  });

  it("creates the first account without a token while setup is open", async () => {
    const calls = stub({
      "/api/v1/auth/session": () =>
        Response.json({
          ...signedOut,
          setup_required: true,
          setup_token_required: false,
          setup_open_seconds: 600,
        }),
      "/api/v1/auth/setup": () =>
        Response.json({ ...signedOut, authenticated: true, username: "admin", csrf_token: "c" }),
    });
    renderGate();

    expect(await screen.findByText(/open for about 10 more minutes/)).toBeDefined();
    expect(screen.queryByLabelText("Setup token")).toBeNull();
    fireEvent.change(screen.getByLabelText("Password (at least 12 characters)"), {
      target: { value: "a-long-password-123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("console")).toBeDefined();
    const setup = calls.find((c) => c.url === "/api/v1/auth/setup");
    expect(JSON.parse(setup?.init?.body as string)).toEqual({
      username: "admin",
      password: "a-long-password-123",
    });
  });

  it("signs in and then shows the console", async () => {
    const calls = stub({
      "/api/v1/auth/session": () => Response.json(signedOut),
      "/api/v1/auth/login": () =>
        Response.json({ ...signedOut, authenticated: true, username: "admin", csrf_token: "csrf-123" }),
    });
    renderGate();

    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "admin" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret-secret" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("console")).toBeDefined();
    const login = calls.find((c) => c.url === "/api/v1/auth/login");
    expect(login?.init?.method).toBe("POST");
    expect(JSON.parse(login?.init?.body as string)).toEqual({
      username: "admin",
      password: "secret-secret",
    });
  });

  it("explains a wrong password", async () => {
    stub({
      "/api/v1/auth/session": () => Response.json(signedOut),
      "/api/v1/auth/login": () => new Response(null, { status: 401 }),
    });
    renderGate();

    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "admin" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "nope-nope-nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect((await screen.findByRole("alert")).textContent).toBe("Wrong username or password.");
  });

  it("says when the sign-in portal named no account here", async () => {
    stub({ "/api/v1/auth/session": () => Response.json({ ...signedOut, portal_refused: true }) });
    renderGate();
    expect((await screen.findByRole("status")).textContent).toContain("Your sign-in portal named an account that does not exist here");
    expect(screen.getByLabelText("Password")).toBeDefined(); // a password still works
  });

  it("offers single sign-on and says why it failed", async () => {
    window.history.replaceState(null, "", "/?sso=not_linked");
    stub({ "/api/v1/auth/session": () => Response.json({ ...signedOut, sso_name: "Authentik" }) });
    renderGate();
    const link = await screen.findByRole("link", { name: "Sign in with Authentik" });
    expect(link.getAttribute("href")).toBe("/api/v1/auth/oidc/start");
    expect((await screen.findByRole("alert")).textContent).toContain("no account here is linked to it");
    expect(window.location.search).toBe(""); // read once
    window.history.replaceState(null, "", "/");
  });
});
