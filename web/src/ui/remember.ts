/** Small per-browser conveniences (an open panel, the last conversation). Storage can
 * be missing or blocked (private windows): then nothing is remembered. */
export function recall(key: string): string | null {
  try {
    return window.localStorage.getItem(`nexus3d.${key}`);
  } catch {
    return null;
  }
}

export function remember(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(`nexus3d.${key}`);
    else window.localStorage.setItem(`nexus3d.${key}`, value);
  } catch {
    // Not remembered; everything still works.
  }
}
