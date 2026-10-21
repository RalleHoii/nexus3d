import { describe, expect, it } from "vitest";

import { suggestRelation } from "./relations";

describe("suggestRelation", () => {
  it.each([
    ["container", "host", "runs_on"],
    ["vm", "host", "runs_on"],
    ["database", "vm", "runs_on"],
    ["device", "device", "connects_to"],
    ["host", "device", "connects_to"],
    ["host", "network", "member_of"],
    ["container", "network", "member_of"],
    ["website", "database", "depends_on"],
    ["host", "host", "depends_on"],
    ["vm", "vm", "depends_on"],
  ] as const)("%s to %s is %s", (from, to, expected) => {
    expect(suggestRelation(from, to)).toBe(expected);
  });
});
