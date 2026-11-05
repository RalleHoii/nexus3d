/** A label's box on screen: left, top, right, bottom. */
export type Box = [number, number, number, number];

/** The first of ``candidates`` that covers none of ``placed``, or -1. */
export function firstFree(candidates: readonly Box[], placed: readonly Box[]): number {
  return candidates.findIndex((box) => !placed.some((p) => box[0] < p[2] && p[0] < box[2] && box[1] < p[3] && p[1] < box[3]));
}
