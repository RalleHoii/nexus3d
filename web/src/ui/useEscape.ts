import { useEffect } from "react";

import { isTyping } from "./keys";

/** Calls `onEscape` when Escape is pressed anywhere except where text is typed (fields,
 * text areas, selects): there Escape belongs to the field. */
export function useEscape(onEscape: () => void): void {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || isTyping(event.target)) return;
      onEscape();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [onEscape]);
}
