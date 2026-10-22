import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SessionInfo } from "../api/client";
import { session } from "../test/session";
import { AuthGate } from "./AuthGate";
import { creationOptions, credentialJson, requestOptions } from "./webauthn";

const pending: SessionInfo = {
  authenticated: false,
  username: "admin",
  csrf_token: "pending-csrf",
  setup_required: false,
  setup_token_required: false,
  setup_open_seconds: 0,
  pending_second_factor: true,
  needs_second_factor: false,
};

type Call = { url: string; method: string; body: unknown; headers: Record<string, string> };

function stub(routes: Record<string, (body: unknown) => Response>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const body: unknown = init?.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ url, method: init?.method ?? "GET", body, headers: (init?.headers ?? {}) as Record<string, string> });
      const route = routes[url];
      return Promise.resolve(route ? route(body) : new Response(null, { status: 404 }));
    }),
  );
  return calls;
}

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

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("the second sign-in step", () => {
  it("finishes with a code from the app, sending the pending session's CSRF token", async () => {
    const calls = stub({
      "/api/v1/auth/session": () => Response.json(pending),
      "/api/v1/auth/mfa": (body) =>
        (body as { code?: string }).code === "123456"
          ? Response.json(session("admin"))
          : new Response(null, { status: 401 }),
    });
    renderGate();
    expect(await screen.findByRole("heading", { name: "Second step" })).toBeDefined();
    expect(screen.queryByText("console")).toBeNull();

    const field = screen.getByLabelText("Code from the authenticator app");
    fireEvent.change(field, { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "That code does not match. Try the next one.");

    fireEvent.change(field, { target: { value: "123 456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("console")).toBeDefined();
    const sent = calls.filter((c) => c.url === "/api/v1/auth/mfa");
    expect(sent.at(-1)?.body).toEqual({ code: "123456" });
    expect(sent.at(-1)?.headers["X-CSRF-Token"]).toBe("pending-csrf");
  });

  it("takes a recovery code instead", async () => {
    const calls = stub({
      "/api/v1/auth/session": () => Response.json(pending),
      "/api/v1/auth/mfa": () => Response.json(session("admin")),
    });
    renderGate();
    fireEvent.click(await screen.findByRole("button", { name: "Use a recovery code" }));
    fireEvent.change(screen.getByLabelText("Recovery code"), { target: { value: " ABCD-EFGH-JKLM " } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("console")).toBeDefined();
    expect(calls.find((c) => c.url === "/api/v1/auth/mfa")?.body).toEqual({ recovery_code: "ABCD-EFGH-JKLM" });
  });

  it("says when there were too many attempts", async () => {
    stub({
      "/api/v1/auth/session": () => Response.json(pending),
      "/api/v1/auth/mfa": () => new Response(null, { status: 429 }),
    });
    renderGate();
    fireEvent.change(await screen.findByLabelText("Code from the authenticator app"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Too many/);
  });

  it("can be cancelled, which signs out", async () => {
    const calls = stub({
      "/api/v1/auth/session": () => Response.json(pending),
      "/api/v1/auth/logout": () => Response.json({ ...pending, pending_second_factor: false, username: null }),
    });
    renderGate();
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeDefined();
    expect(calls.some((c) => c.url === "/api/v1/auth/logout" && c.method === "POST")).toBe(true);
  });
});

describe("an administrator who must set up a second factor", () => {
  it("stays on the setup screen until it continues", async () => {
    let needs = true;
    stub({
      "/api/v1/auth/session": () => Response.json({ ...session("admin"), needs_second_factor: needs }),
      "/api/v1/account/second-factors": () =>
        Response.json({ totp: !needs, recovery_codes_left: needs ? 0 : 10, passkeys: [], required: true }),
      "/api/v1/account/totp/setup": () =>
        Response.json({ secret: "JBSWY3DPEHPK3PXP", uri: "otpauth://totp/Nexus3d:admin?secret=JBSWY3DPEHPK3PXP" }),
      "/api/v1/account/totp/enable": () => {
        needs = false;
        return Response.json({ codes: ["AAAA-BBBB-CCCC", "DDDD-EEEE-FFFF"] });
      },
    });
    renderGate();
    expect(await screen.findByRole("heading", { name: "Set up a second factor" })).toBeDefined();
    const go = screen.getByRole("button", { name: "Continue to the console" });
    expect(go.hasAttribute("disabled")).toBe(true);

    fireEvent.click(await screen.findByRole("button", { name: "Set up…" }));
    expect(await screen.findByRole("img", { name: "QR code for the authenticator app" })).toBeDefined();
    expect(screen.getByLabelText("Setup key").textContent).toBe("JBSW Y3DP EHPK 3PXP");
    fireEvent.change(screen.getByLabelText("Code from the app"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));

    // The codes stay on screen although the requirement is met by now.
    const list = await screen.findByRole("list", { name: "Recovery codes" });
    expect(list.textContent).toContain("AAAA-BBBB-CCCC");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Continue to the console" }).hasAttribute("disabled")).toBe(false);
    });
    expect(screen.queryByText("console")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "I have saved them" }));
    fireEvent.click(screen.getByRole("button", { name: "Continue to the console" }));
    expect(await screen.findByText("console")).toBeDefined();
  });
});

describe("an invitation link", () => {
  it("creates the account with the chosen name and password", async () => {
    window.history.replaceState(null, "", "/?invite=invitation-token-0123456789");
    const calls = stub({
      "/api/v1/auth/session": () => Response.json({ ...pending, pending_second_factor: false, username: null, csrf_token: null }),
      "/api/v1/auth/invitation?token=invitation-token-0123456789": () =>
        Response.json({ valid: true, role: "operator", expires_at: "2026-01-18T12:00:00Z" }),
      "/api/v1/auth/invitation/accept": () => Response.json(session("operator")),
    });
    renderGate();
    expect(await screen.findByRole("heading", { name: "Join Nexus3d" })).toBeDefined();
    expect(screen.getByText("Operator")).toBeDefined();
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "otto" } });
    fireEvent.change(screen.getByLabelText("Password (at least 12 characters)"), { target: { value: "a long and unusual passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("console")).toBeDefined();
    expect(calls.find((c) => c.url === "/api/v1/auth/invitation/accept")?.body).toEqual({
      token: "invitation-token-0123456789",
      username: "otto",
      password: "a long and unusual passphrase",
    });
    expect(window.location.search).toBe(""); // the token leaves the address bar
  });

  it("says when it is used or expired, and leads to the sign-in", async () => {
    window.history.replaceState(null, "", "/?invite=invitation-token-used-012345");
    stub({
      "/api/v1/auth/session": () => Response.json({ ...pending, pending_second_factor: false, username: null, csrf_token: null }),
      "/api/v1/auth/invitation?token=invitation-token-used-012345": () => Response.json({ valid: false }),
    });
    renderGate();
    expect(await screen.findByRole("heading", { name: "Invitation not valid" })).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Go to sign-in" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeDefined();
  });
});

describe("passkey data", () => {
  const b64 = (bytes: number[]) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

  it("turns the server's base64url fields into buffers", () => {
    const create = creationOptions({
      challenge: b64([251, 255, 0, 1]),
      rp: { id: "nexus3d.example", name: "Nexus3d" },
      user: { id: b64([1, 2, 3]), name: "admin", displayName: "admin" },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      excludeCredentials: [{ id: b64([9, 9]), type: "public-key" }],
    });
    expect([...new Uint8Array(create.challenge as ArrayBuffer)]).toEqual([251, 255, 0, 1]);
    expect([...new Uint8Array(create.user.id as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect([...new Uint8Array(create.excludeCredentials?.[0]?.id as ArrayBuffer)]).toEqual([9, 9]);
    const get = requestOptions({ challenge: b64([7]), allowCredentials: [] });
    expect([...new Uint8Array(get.challenge as ArrayBuffer)]).toEqual([7]);
  });

  it("sends the browser's answer as base64url", () => {
    const buffer = (bytes: number[]) => new Uint8Array(bytes).buffer;
    const answer = credentialJson({
      id: "id",
      rawId: buffer([251, 255]),
      type: "public-key",
      authenticatorAttachment: "platform",
      getClientExtensionResults: () => ({}),
      response: {
        clientDataJSON: buffer([1]),
        authenticatorData: buffer([2]),
        signature: buffer([3]),
        userHandle: null,
      },
    } as unknown as PublicKeyCredential);
    expect(answer).toMatchObject({
      rawId: "-_8",
      response: { clientDataJSON: "AQ", authenticatorData: "Ag", signature: "Aw", userHandle: null },
    });
  });
});
