import { describe, expect, it } from "vitest";

import { FrameJudge, SAMPLES } from "./frames";

function feed(judge: FrameJudge, deltas: number[]): boolean {
  return deltas.some((d) => judge.add(d));
}

describe("judging the frame rate on demand (review of the city upgrade, H1)", () => {
  it("does not count pauses between frames", () => {
    const judge = new FrameJudge();
    // A smooth intro, then a hover now and then: single frames seconds apart.
    const intro = Array<number>(120).fill(1 / 60);
    const hovers = Array.from({ length: 200 }, (_, i) => (i % 2 ? 3 : 1 / 60));
    expect(feed(judge, [...intro, ...hovers])).toBe(false);
  });

  it("finds frames that are really slow, once", () => {
    const judge = new FrameJudge();
    const slow = Array<number>(SAMPLES).fill(1 / 15);
    expect(feed(judge, slow)).toBe(true);
    expect(feed(judge, slow)).toBe(false); // judged already
  });

  it("needs enough frames before it judges", () => {
    expect(feed(new FrameJudge(), Array<number>(SAMPLES - 1).fill(1 / 15))).toBe(false);
  });
});
