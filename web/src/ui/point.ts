/** Where to open a menu: at the pointer, or below the element for the keyboard. */
export function menuPoint(event: React.MouseEvent<HTMLElement>): { x: number; y: number } {
  if (event.clientX || event.clientY) return { x: event.clientX, y: event.clientY };
  const rect = event.currentTarget.getBoundingClientRect();
  return { x: rect.left + 16, y: rect.bottom };
}
