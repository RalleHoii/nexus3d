import { useRef } from "react";

export type Point2 = { x: number; y: number };

/** A connection being dragged from a resource: a line to the point under the pointer. */
export interface Drag {
  fromId: string;
  start: Point2;
  moved: boolean;
}


/** Pixels a right-button drag may move and still count as a click (it pans the view). */
export const CLICK_SLOP = 5;

/**
 * Right click opens a menu, a right-button drag pans the view. Browsers send the
 * `contextmenu` event on pointer down (Linux, macOS) or up (Windows), so the menu
 * waits for the button to come up and is dropped if the pointer moved in between.
 */
export function useRightClick() {
  const gesture = useRef<{ at: Point2; moved: boolean; up: boolean } | null>(null);
  const pending = useRef<(() => void) | null>(null);
  return {
    open: (show: () => void) => {
      const g = gesture.current;
      if (!g) show(); // keyboard or a long press: no right button involved
      else if (g.moved) return;
      else if (g.up) show();
      else pending.current = show;
    },
    handlers: {
      onPointerDownCapture: (e: React.PointerEvent) => {
        pending.current = null;
        gesture.current = e.button === 2 ? { at: { x: e.clientX, y: e.clientY }, moved: false, up: false } : null;
      },
      onPointerMoveCapture: (e: React.PointerEvent) => {
        const g = gesture.current;
        if (g && !g.up && Math.hypot(e.clientX - g.at.x, e.clientY - g.at.y) > CLICK_SLOP) g.moved = true;
      },
      onPointerUpCapture: (e: React.PointerEvent) => {
        const g = gesture.current;
        if (e.button !== 2 || !g) return;
        g.up = true;
        if (!g.moved) pending.current?.();
        pending.current = null;
      },
      onContextMenu: (e: React.MouseEvent) => {
        e.preventDefault(); // never the browser's menu over the scene
      },
    },
  };
}
