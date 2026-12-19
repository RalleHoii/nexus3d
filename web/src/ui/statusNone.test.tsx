import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import type { Resource } from "../api/client";
import { sortResources } from "../console/sortResources";
import { STATUSES } from "../topology/vocabulary";
import { StatusIcon } from "./StatusIcon";

afterEach(cleanup);

it("shows a network without status as such, not as unknown, and lists it last", () => {
  render(<StatusIcon status="none" />);
  expect(screen.getByRole("img", { name: "No status" })).toBeDefined();
  // Not one of the statuses one filters or counts by.
  expect(STATUSES).not.toContain("none");
  const of = (id: string, status: Resource["status"]) =>
    ({ id, name: id, status, type: "network", zone: null, tags: [], source_id: "s" }) as unknown as Resource;
  const sorted = sortResources([of("net", "none"), of("gone", "unknown"), of("ok", "healthy")], "status", true, () => "s");
  expect(sorted.map((r) => r.id)).toEqual(["gone", "ok", "net"]);
});

it("shows a check the rules refuse as misconfigured: not unknown, not counted (live test 2026-12-19)", () => {
  render(<StatusIcon status="misconfigured" />);
  expect(screen.getByRole("img", { name: "Misconfigured" })).toBeDefined();
  expect(STATUSES).not.toContain("misconfigured");
  const of = (id: string, status: Resource["status"]) =>
    ({ id, name: id, status, type: "device", zone: null, tags: [], source_id: "s" }) as unknown as Resource;
  const sorted = sortResources(
    [of("ok", "healthy"), of("blocked", "misconfigured"), of("gone", "unknown")],
    "status",
    true,
    () => "s",
  );
  // After the unknown, before the healthy: something to fix, but nothing down.
  expect(sorted.map((r) => r.id)).toEqual(["gone", "blocked", "ok"]);
});
