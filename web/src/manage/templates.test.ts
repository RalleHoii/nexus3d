import { describe, expect, it } from "vitest";

import { buildTemplate, rowsFor, TEMPLATES } from "./templates";

const byId = (id: string) => {
  const t = TEMPLATES.find((x) => x.id === id);
  if (!t) throw new Error(id);
  return t;
};

function filled(id: string, counts: Record<string, number>, taken = new Set<string>()) {
  const template = byId(id);
  const rows = Object.fromEntries(
    template.roles.map((role) => [role.id, rowsFor(role, counts[role.id] ?? role.count, [], taken)]),
  );
  return buildTemplate(template, rows, "rack", (a) => (a ? { kind: "tcp", host: a, port: 22 } : null));
}

describe("templates", () => {
  it("builds a host with three containers that run on it", () => {
    const resources = filled("docker", {});
    expect(resources.map((r) => [r.name, r.type, r.runs_on])).toEqual([
      ["docker-host", "host", null],
      ["container-1", "container", "docker-host"],
      ["container-2", "container", "docker-host"],
      ["container-3", "container", "docker-host"],
    ]);
    expect(resources.every((r) => r.zone === "rack")).toBe(true);
  });

  it("builds a router with two switches connected to it", () => {
    const resources = filled("network", { switches: 2, aps: 0 });
    expect(resources.map((r) => [r.name, r.connects_to])).toEqual([
      ["router", []],
      ["switch-1", ["router"]],
      ["switch-2", ["router"]],
    ]);
  });

  it("connects access points to the first switch, or to nothing without one", () => {
    expect(filled("network", { switches: 1, aps: 1 })[2]?.connects_to).toEqual(["switch-1"]);
    expect(filled("network", { switches: 0, aps: 1 })[1]?.connects_to).toEqual([]);
  });

  it("avoids names that are taken and keeps typed rows", () => {
    const role = byId("docker").roles[1];
    if (!role) throw new Error("role");
    const rows = rowsFor(role, 2, [], new Set(["container-1"]));
    expect(rows.map((r) => r.name)).toEqual(["container-1-2", "container-2"]);
    const more = rowsFor(role, 3, [{ name: "web", address: "" }, ...rows.slice(1)], new Set());
    expect(more.map((r) => r.name)).toEqual(["web", "container-2", "container-3"]);
  });
});
