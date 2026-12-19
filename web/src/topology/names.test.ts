import { expect, it } from "vitest";

import type { Relation, Resource, Source } from "../api/client";
import { matches, NO_FILTERS } from "./filters";
import { namesOf } from "./names";

const source = (id: string, name: string): Source => ({
  id, name, kind: "docker", capabilities: [], last_sync_at: null, last_sync_error: null, resource_count: 1, managed_by: "console",
});
const resource = (id: string, src: string, type: Resource["type"], name: string): Resource => ({
  id, source_id: src, external_id: id, type, name, zone: null, attributes: {}, status: "healthy",
  stale: false, simulated: false, flapping: false, unconfirmed: false, last_seen_at: "2026-10-31T00:00:00Z",
});
const runsOn = (from: string, to: string): Relation => ({ id: `${from}>${to}`, from_id: from, to_id: to, type: "runs_on", origin: "discovered" });

const sources = [source("a", "docker-mgmt01"), source("b", "docker-nexus01")];
const resources = [
  resource("ha", "a", "host", "mgmt01"),
  resource("hb", "b", "host", "nexus01"),
  resource("na", "a", "network", "hawser_default"),
  resource("nb", "b", "network", "hawser_default"),
  resource("ca", "a", "container", "sonarr"),
];
const names = namesOf(resources, [runsOn("ca", "ha")], sources);

it("tells apart what has the same name by its host, and leaves the rest alone", () => {
  const byId = new Map(resources.map((r) => [r.id, r]));
  const shown = (id: string) => names.shown(byId.get(id) ?? resources[0] as Resource);
  expect(shown("na")).toBe("hawser_default · mgmt01");
  expect(shown("nb")).toBe("hawser_default · nexus01");
  expect(shown("ca")).toBe("sonarr"); // unique: no suffix
  expect(names.hostOf("ca")).toBe("mgmt01"); // runs on
  expect(names.hostOf("ha")).toBeNull(); // a host itself
});

it("finds a host's networks and containers by the host's name", () => {
  const filters = { ...NO_FILTERS, query: "mgmt01" };
  const found = resources.filter((r) => matches(r, filters, names.hostOf(r.id))).map((r) => r.id);
  expect(found.sort()).toEqual(["ca", "ha", "na"]);
});

it("falls back to the source's name when a source has several hosts", () => {
  const two = [...resources, resource("ha2", "a", "host", "mgmt02")];
  expect(namesOf(two, [], sources).hostOf("na")).toBe("docker-mgmt01");
});
