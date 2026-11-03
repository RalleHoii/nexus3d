import { describe, expect, it } from "vitest";

import type { Relation, Resource } from "../api/client";
import { chain, composeProject, hierarchy } from "./hierarchy";

const r = (id: string, attributes: Record<string, string> = {}): Resource => ({
  id, source_id: "s", external_id: id, type: "container", name: id, zone: null, attributes,
  status: "healthy", stale: false, simulated: false, flapping: false, unconfirmed: false, last_seen_at: "2026-11-03T00:00:00Z",
});
const runsOn = (id: string, from: string, to: string, type: Relation["type"] = "runs_on"): Relation => ({
  id, type, origin: "discovered", from_id: from, to_id: to,
});

describe("what runs on what", () => {
  it("follows runs_on from the node down, with one parent each", () => {
    const tree = hierarchy(
      [r("node"), r("guest"), r("app"), r("db")],
      [runsOn("1", "guest", "node"), runsOn("2", "app", "guest"), runsOn("3", "app", "db"), runsOn("4", "db", "guest", "depends_on")],
    );
    expect(chain(tree, "app")).toEqual(["node", "guest", "app"]);
    expect(tree.root("app")).toBe("node");
    expect(tree.depth("app")).toBe(2);
    expect(tree.children.get("guest")).toEqual(["app"]);
    expect(tree.parent.has("db")).toBe(false); // depends_on is no hierarchy
  });

  it("breaks a cycle and ignores what is not there", () => {
    const tree = hierarchy([r("a"), r("b")], [runsOn("1", "a", "b"), runsOn("2", "b", "a"), runsOn("3", "a", "gone")]);
    expect(chain(tree, "a").length + chain(tree, "b").length).toBe(3);
    expect(tree.root("a")).toBe(tree.root("b"));
  });

  it("reads a container's Compose project", () => {
    expect(composeProject(r("x", { project: "media" }))).toBe("media");
    expect(composeProject(r("y"))).toBeNull();
  });
});
