import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("shows the backend version when the health check succeeds", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(Response.json({ status: "ok", version: "1.2.3" }))),
    );

    render(<App />);

    expect(await screen.findByText("ok (v1.2.3)")).toBeDefined();
  });

  it("reports an unreachable backend", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response(null, { status: 502 }))),
    );

    render(<App />);

    expect(await screen.findByText("unreachable")).toBeDefined();
  });
});
