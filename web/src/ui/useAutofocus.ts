import { type RefObject, useEffect } from "react";

/** Moves focus to the `[data-autofocus]` element inside `root` when it appears. */
export function useAutofocus(root: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    root.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
  }, [root]);
}
