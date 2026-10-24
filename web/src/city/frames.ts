/**
 * Whether frames are slow here, judged only from frames that follow each other: the
 * city renders on demand, so a pause between two frames (nothing moved) is no slow
 * frame. Review of the city upgrade: a monitor counting pauses switched "Auto" to
 * Plain on every machine.
 */
export const GAP_SECONDS = 0.1;
export const SAMPLES = 90;
export const SLOW_FPS = 24;

export class FrameJudge {
  private deltas: number[] = [];
  private judged = false;

  /** One frame's time since the last; true once, when the frames are judged slow. */
  add(delta: number): boolean {
    if (this.judged || delta <= 0 || delta > GAP_SECONDS) return false;
    this.deltas.push(delta);
    if (this.deltas.length > SAMPLES) this.deltas.shift();
    if (this.deltas.length < SAMPLES) return false;
    const sorted = [...this.deltas].sort((a, b) => a - b);
    const median = sorted[Math.floor(sorted.length / 2)] ?? 0;
    if (median > 0 && 1 / median < SLOW_FPS) {
      this.judged = true;
      return true;
    }
    return false;
  }
}
