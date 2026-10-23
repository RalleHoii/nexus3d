import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { session, signedIn } from "../test/session";
import type { ConsoleSettings } from "../api/client";
import { AppearancePanel, MyTheme } from "./AppearancePanels";
import { ThemeProvider } from "./ThemeProvider";

let calls: { url: string; body: unknown }[];
let installation: string | null;
let failAppearance: boolean;
let failSave: boolean;

beforeEach(() => {
  calls = [];
  installation = null;
  failAppearance = failSave = false;
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      if (url === "/api/v1/appearance")
        return Promise.resolve(
          failAppearance ? new Response("x", { status: 502 }) : Response.json({ theme_default: installation }),
        );
      if (url === "/api/v1/account/theme")
        return Promise.resolve(
          failSave ? Response.json({ detail: "boom" }, { status: 500 }) : new Response(null, { status: 204 }),
        );
      if (url === "/api/v1/auth/session") return Promise.resolve(Response.json({ ...session("viewer"), theme: null }));
      return Promise.resolve(Response.json({}, { status: 404 }));
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(theme: string | null = null) {
  const client = signedIn("viewer");
  client.setQueryData(["session"], { ...session("viewer"), theme });
  render(
    <QueryClientProvider client={client}>
      <ThemeProvider>
        <MyTheme />
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

const theme = () => document.documentElement.dataset.theme;

describe("themes in the console (ADR 0018)", () => {
  it("uses the account's own theme first", async () => {
    installation = "mono";
    show("holo");
    await waitFor(() => {
      expect(theme()).toBe("holo");
    });
    expect(document.documentElement.style.getPropertyValue("--bg")).toBe("#04121a");
  });

  it("falls back to the installation's theme, then to Neon night", async () => {
    installation = "miniature";
    show();
    await waitFor(() => {
      expect(theme()).toBe("miniature");
    });
    expect(document.documentElement.style.colorScheme).toBe("light");
    cleanup();
    installation = null;
    show();
    await waitFor(() => {
      expect(theme()).toBe("neon");
    });
  });

  it("applies a chosen theme at once, stores it with the account and remembers it here", async () => {
    show();
    fireEvent.click(await screen.findByLabelText(/^Black and white/));
    await waitFor(() => {
      expect(theme()).toBe("mono");
    });
    expect(calls.find((c) => c.url === "/api/v1/account/theme")?.body).toEqual({ theme: "mono" });
    expect(window.localStorage.getItem("nexus3d.theme")).toBe("mono");
    fireEvent.click(screen.getByLabelText(/^The installation's/));
    await waitFor(() => {
      expect(calls.filter((c) => c.url === "/api/v1/account/theme").at(-1)?.body).toEqual({ theme: null });
    });
  });

  it("never hands one account's own theme to the next on this browser (review M8b #6)", async () => {
    // Account A, with its own theme Black and white, used this browser last; then the
    // installation's theme cannot be read.
    window.localStorage.setItem("nexus3d.theme", "mono");
    failAppearance = true;
    const client = signedIn("viewer");
    client.setQueryData(["session"], { ...session("viewer"), username: "bob", theme: null });
    render(
      <QueryClientProvider client={client}>
        <ThemeProvider>
          <span />
        </ThemeProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => {
      expect(client.getQueryState(["appearance"])?.status).toBe("error");
    });
    expect(theme()).toBe("neon");
  });

  it("puts the picker back when saving fails (review M8b #7)", async () => {
    failSave = true;
    show();
    fireEvent.click(await screen.findByLabelText(/^Black and white/));
    await screen.findByRole("alert");
    await waitFor(() => {
      expect(theme()).toBe("neon");
    });
    expect(screen.getByLabelText<HTMLInputElement>(/^Black and white/).checked).toBe(false);
    expect(screen.getByLabelText<HTMLInputElement>(/^The installation's/).checked).toBe(true);
  });

  it("puts the installation's picker back when saving fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(Response.json({ detail: "boom" }, { status: 500 }))),
    );
    const settings = { appearance: { theme_default: "holo" } } as unknown as ConsoleSettings;
    render(
      <QueryClientProvider client={signedIn("admin")}>
        <AppearancePanel settings={settings} submitLabel="Save" />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByLabelText(/^Black and white/));
    await screen.findByText(/boom|failed|error/i);
    expect(screen.getByLabelText<HTMLInputElement>(/^Holo/).checked).toBe(true);
  });
});
