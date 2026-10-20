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
  it("asks for the setup token on a fresh installation", async () => {
    stub({ "/api/v1/auth/session": () => Response.json({ ...signedOut, setup_required: true }) });
    renderGate();

    expect(await screen.findByRole("heading", { name: "Create the first account" })).toBeDefined();
    expect(screen.getByLabelText("Setup token")).toBeDefined();
  });

  it("signs in and then shows the console", async () => {
    const calls = stub({
      "/api/v1/auth/session": () => Response.json(signedOut),
      "/api/v1/auth/login": () =>
        Response.json({
          authenticated: true,
          username: "admin",
          csrf_token: "csrf-123",
          setup_required: false,
        }),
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
});
