import type { Camera, Vector3 } from "three";

/** Whether a point lies in the camera's view, with a margin (NDC units) kept free. */
export function inView(camera: Camera, point: Vector3, margin = 0.15): boolean {
  const p = point.clone().project(camera);
  const edge = 1 - margin;
  return p.z < 1 && Math.abs(p.x) <= edge && Math.abs(p.y) <= edge;
}
