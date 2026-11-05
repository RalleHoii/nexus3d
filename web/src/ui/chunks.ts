import { type ComponentType, lazy, type LazyExoticComponent } from "react";

/** A part of the console that could not be loaded after an update: the page loaded an
 * older `index.html` (from before the update), which names chunks the update removed
 * (finding 3 of 2026-11-05: the 3D view stayed black). */
export class NewVersionError extends Error {
  constructor() {
    super("A new version of Nexus3d is available. Reload the page.");
    this.name = "NewVersionError";
  }
}

const KEY = "nexus3d.reloaded-for-update";
/** A second failure this soon after the reload is not fixed by reloading again. */
const AGAIN_AFTER_MS = 60_000;

/** Reload the page once; false (no reload) if it was reloaded for this a minute ago,
 * so a chunk that is really gone never makes the page reload in a loop. */
export function reloadOnce(storage: Pick<Storage, "getItem" | "setItem"> | null = safeSession(), reload = () => {
  window.location.reload();
}): boolean {
  if (!storage) return false;
  try {
    const last = Number(storage.getItem(KEY) ?? 0);
    if (Date.now() - last < AGAIN_AFTER_MS) return false;
    storage.setItem(KEY, String(Date.now()));
  } catch {
    return false;
  }
  reload();
  return true;
}

function safeSession(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

/** `lazy`, but a chunk that fails to load reloads the page once, and then says why. */
export function lazyChunk<P>(
  load: () => Promise<{ default: ComponentType<P> }>,
): LazyExoticComponent<ComponentType<P>> {
  return lazy(() =>
    load().catch((): Promise<{ default: ComponentType<P> }> => {
      if (reloadOnce()) return new Promise(() => undefined); // the page is reloading
      throw new NewVersionError();
    }),
  );
}
