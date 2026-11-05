import { expect, it } from "vitest";

import { firstFree } from "./placement";

it("moves a label to its next free place instead of over another (finding 10 of 2026-11-05)", () => {
  const taken: [number, number, number, number][] = [[0, 0, 80, 20]];
  expect(firstFree([[10, 5, 90, 25]], taken)).toBe(-1); // its own place is covered: hidden
  expect(firstFree([[10, 5, 90, 25], [100, 5, 180, 25]], taken)).toBe(1); // the next corner
  expect(firstFree([[80, 0, 160, 20]], taken)).toBe(0); // touching is not covering
});
