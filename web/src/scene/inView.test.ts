import { PerspectiveCamera, Vector3 } from "three";
import { expect, it } from "vitest";

import { inView } from "./inView";

it("tells a point in the picture from one outside it or behind the camera", () => {
  const camera = new PerspectiveCamera(50, 1, 0.1, 1000);
  camera.position.set(0, 20, 20);
  camera.lookAt(0, 0, 0);
  camera.updateMatrixWorld();
  expect(inView(camera, new Vector3(0, 0, 0))).toBe(true);
  expect(inView(camera, new Vector3(80, 0, 0))).toBe(false);
  expect(inView(camera, new Vector3(0, 40, 60))).toBe(false); // behind
});
