import { describe, expect, it, vi } from "vitest";

import type { Resource } from "../api/client";
import type { MenuEntry } from "../ui/Menu";
import { resourceMenu } from "./menus";
import type { ResourceActions } from "./useResourceActions";

function resource(externalId: string, attributes: Record<string, string> = {}): Resource {
  return {
    id: "r1",
    source_id: "s1",
    external_id: externalId,
    type: "device",
    name: "router.example.org",
    zone: null,
    attributes,
    status: "unknown",
    stale: false,
    simulated: false,
    flapping: false, unconfirmed: false,
    last_seen_at: "2026-01-01T00:00:00Z",
  };
}

function actions(admin: boolean): ResourceActions & { exclude: ReturnType<typeof vi.fn> } {
  return {
    managed: () => ({ handle: null, reason: "Found on the network." }),
    canExclude: (r: Resource) => admin && r.external_id.startsWith("device:"),
    exclude: vi.fn(),
  } as unknown as ResourceActions & { exclude: ReturnType<typeof vi.fn> };
}

const intents = { investigate: vi.fn(), edit: vi.fn(), connect: vi.fn(), whatIf: vi.fn() };
const found = resource("device:02:00:00:00:00:01", { mac: "02:00:00:00:00:01", discovered: "neighbour table" });

function entry(entries: MenuEntry[], id: string) {
  return entries.find((e) => e !== "separator" && e.id === id) as Exclude<MenuEntry, "separator"> | undefined;
}

describe("excluding a discovered device (ADR 0027)", () => {
  it("is offered for devices the agents found, to administrators", () => {
    const admin = actions(true);
    const exclude = entry(resourceMenu(found, admin, intents).entries, "exclude");
    expect(exclude?.label).toBe("Exclude from discovery");
    expect(exclude?.disabled).toBe(false);
    exclude?.onSelect();
    expect(admin.exclude).toHaveBeenCalledWith(found);
    expect(entry(resourceMenu(found, actions(false), intents).entries, "exclude")?.disabled).toBe(true);
  });

  it("is not offered for anything else", () => {
    const declared = resource("router");
    expect(entry(resourceMenu(declared, actions(true), intents).entries, "exclude")).toBeUndefined();
  });
});
