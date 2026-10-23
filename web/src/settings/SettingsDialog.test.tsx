import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { signedIn } from "../test/session";
import { SettingsDialog } from "./SettingsDialog";
import { SETTINGS_GROUPS, SETTINGS_TABS } from "./tabs";

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(Response.json({}, { status: 404 }))),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function show(role: "admin" | "operator", initialTab?: string) {
  render(
    <QueryClientProvider client={signedIn(role)}>
      <SettingsDialog onClose={() => undefined} initialTab={initialTab} />
    </QueryClientProvider>,
  );
  return screen.getByRole("tablist", { name: "Settings sections" });
}

describe("the settings navigation", () => {
  it("has every section exactly once, in groups", () => {
    const grouped = SETTINGS_GROUPS.flatMap((g) => g.tabs.map((t) => t.tab));
    expect([...grouped].sort()).toEqual([...SETTINGS_TABS].sort());
  });

  it("lists the sections on the left, named by their title only", () => {
    const list = show("admin", "Servers");
    expect(list.getAttribute("aria-orientation")).toBe("vertical");
    const tabs = within(list).getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toContain("ServersAgents in other networks");
    expect(within(list).getByRole("tab", { name: "Servers" }).getAttribute("aria-selected")).toBe("true");
  });

  it("moves with the arrow keys, Home and End", () => {
    const list = show("admin", "Websites");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(within(list).getByRole("tab", { name: "Docker" }).getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(within(list).getByRole("tab", { name: "Docker" }));
    fireEvent.keyDown(list, { key: "End" });
    expect(within(list).getByRole("tab", { name: "Security" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(within(list).getByRole("tab", { name: "Websites" }).getAttribute("aria-selected")).toBe("true");
  });

  it("shows an operator only what it may change", () => {
    const list = show("operator");
    expect(within(list).getAllByRole("tab").map((t) => t.getAttribute("aria-selected"))).toEqual(["true"]);
    expect(within(list).getByRole("tab", { name: "Zones" })).toBeDefined();
  });
});
