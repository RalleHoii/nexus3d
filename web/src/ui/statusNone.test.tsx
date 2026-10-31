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
