import { describe, expect, it } from "vitest";

import { pageTitle } from "./title";

describe("page title", () => {
  it("names what is down first, then what is degraded", () => {
    expect(pageTitle(2, 1)).toBe("(2 down) Nexus3d");
    expect(pageTitle(0, 1)).toBe("(1 degraded) Nexus3d");
    expect(pageTitle(0, 0)).toBe("Nexus3d");
  });
});
