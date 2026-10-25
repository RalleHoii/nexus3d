import { describe, expect, it } from "vitest";

import { absoluteLink, linkFor, parseLink } from "./link";

const ID = "01a172b1-3f56-70ca-b327-c993632a9d99";

describe("links into the console", () => {
  it("reads what a link points at", () => {
    expect(parseLink(`#/resource/${ID}`)).toEqual({ kind: "resource", id: ID });
    expect(parseLink(`#/incident/${ID.toUpperCase()}`)).toEqual({ kind: "incident", id: ID });
    expect(parseLink(`#/investigation/${ID}`)).toEqual({ kind: "diagnosis", id: ID });
  });

  it("takes nothing else", () => {
    for (const hash of ["", "#", "#/resource/", "#/resource/redis", `#/user/${ID}`, `#/resource/${ID}/x`, `#/resource/${ID}?a=1`, `javascript:#/resource/${ID}`]) {
      expect(parseLink(hash)).toBeNull();
    }
  });

  it("writes the link of a selection", () => {
    expect(linkFor({ kind: "diagnosis", id: ID })).toBe(`#/investigation/${ID}`);
    expect(linkFor(null)).toBe("");
    expect(absoluteLink({ kind: "resource", id: ID }, { origin: "https://nexus.example", pathname: "/" })).toBe(
      `https://nexus.example/#/resource/${ID}`,
    );
  });
});
