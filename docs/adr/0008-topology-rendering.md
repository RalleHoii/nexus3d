# 0008: 3D topology rendering and performance budget

Status: accepted (2026-10-20)

## Context

The topology view must stay readable during an incident, work on modest
hardware, and degrade gracefully where WebGL is missing. It must also be
testable end to end.

## Decision

- **Layout** (`web/src/topology/layout.ts`) is a pure, deterministic function:
  zones in a grid of `ceil(sqrt(n))` columns (natural sort order, resources
  without a zone in a final "cross-zone" area), and inside a zone one row per
  layer from front to back: edge (website, DNS, certificate), proxy, service
  (service, container, VM), data, infra (host, network). No force simulation:
  the same inventory always produces the same picture.
- **Encoding:** shape = resource type (one shared geometry per type); status =
  colour plus material style (healthy neutral, degraded amber, down red with a
  square ground ring and a pulse unless reduced motion is requested, unknown
  wireframe). Labels and the list repeat the status icon. Filtered-out
  resources and their edges are dimmed, not removed, so the picture does not
  jump. Materials are always `transparent` and only `opacity` changes: toggling
  `transparent` at runtime does not recompile the shader in three.js.
- **Labels** are a plain DOM layer above the canvas, positioned by projecting
  anchor points on every rendered frame. drei's `Html` was dropped: each
  instance creates its own React root, and the first instance reliably
  rendered empty (root replaced when the canvas connects its events).
  All resource labels are shown for inventories of up to 40 resources,
  otherwise only the hovered or selected one.
- **Rendering on demand** (`frameloop="demand"`): frames are drawn only when
  something changes; continuous rendering only while a "down" resource pulses
  and the user has not asked for reduced motion.
- **Camera:** the distance is found by projecting the layout's bounding box and
  searching for the closest distance at which it fits (90 % of the viewport).
  "Fit view" re-applies it; resizing alone keeps the user's camera.
- **No WebGL:** the console falls back to the full list view and says why. The
  3D bundle is lazy-loaded, so the list does not wait for it.
- **Testing:** layout invariants are unit-tested (determinism, no overlaps,
  zone order). End-to-end tests (Playwright, software WebGL) click real
  objects in the scene through a dev-only probe (`window.__nexus3d.project`)
  that returns a resource's screen position. Pixel-comparison screenshot tests
  are deliberately not used: software rendering differs between machines;
  screenshots are attached to test reports for human review instead.

## Performance budget and how it is measured

Target: **300 resources at ≥ 50 fps** while orbiting, on an integrated GPU.

Measure with the dev-only harness: `make dev`, then open
`http://127.0.0.1:5173/?perf=300` in a normal (GPU-accelerated) browser. It
renders a deterministic synthetic topology continuously and reports the average
frame rate over 5 s after a 1 s warm-up (`window.__nexus3dPerf`).

Reference measurement in the cloud dev container (headless Chromium, software
rendering via SwiftShader, 4 CPU cores, no GPU), 1440 × 860:

| Resources | fps |
|---|---|
| 25 | 19 |
| 100 | 15 |
| 300 | 11 |

These numbers are a software-rendering lower bound and **do not** verify the
GPU target; even 25 resources only reach 19 fps there. The target must be
confirmed on real hardware and the result recorded here.

## Consequences

Up to a few hundred resources need no instancing. If the GPU measurement misses
the target, the next steps are instanced meshes per type and merging edge
geometry; both fit behind the current component boundaries.
