# 0018: City view and themes

Status: proposed (2026-10-22), **draft for the maintainer: not implemented yet**.
Direction approved in `docs/phase-1/01-plan-agent-und-stadt.md` §6 (decision 3: city
metaphor and a new colour system, master prompt §3.3 and ADR 0007/0008 to be amended
by this ADR) and `docs/phase-1/02-stadt-entwurf.md` (2026-10-21: four themes, Neon
night as the default). Amends the master prompt §3.3 and §8 and extends ADR 0007 and
ADR 0008.

## Context

The master prompt lists the "3D city metaphor" under "not in the MVP" (§3.3) and asks
for a hybrid technical topology (§8, ADR 0008). The maintainer wants a view with more
impact, and decided in M8a on a city with four themes (`docs/phase-1/02-stadt-entwurf.md`,
prototype in `docs/phase-1/design/spike/`). The technical topology stays useful for
precise work. The encoding must stay honest (nothing in the city that does not exist,
no invented values), accessible (status never by colour alone) and fast (300 resources
at ≥ 50 fps on an integrated GPU, ADR 0008).

## Decision

- **Master prompt:** §3.3 no longer excludes the city metaphor; physics layouts, VR and
  mobile 3D optimisation stay excluded. §8 gains the city as a second 3D view; the
  hybrid topology (ADR 0008) stays as the view "Topology".
- **Views:** City · Topology · List · Audit in the header. The City is the default 3D
  view; each user's last choice is remembered. Selection, filters, incident focus,
  context menus, connecting and "Add here" work the same in every view. The list stays
  complete for accessibility and devices without WebGL.
- **Encoding** (the same in every theme):

  | City | Means |
  |---|---|
  | District with its name on the ground | a zone (resources without one: a "cross-zone" district); accent colour from the zone (ADR 0017) |
  | Main road between districts | a network resource connecting hosts (`connects_to`/`member_of`) |
  | Building shape | type: tower = container/service, silo = database, gate = proxy, hall with antenna = host, slim lighthouse = website, lattice mast = DNS, pavilion = certificate, cabinet = device, block = VM |
  | Floors or annexes | children (`runs_on`): a VM's containers as floors, a host's VMs as annexes |
  | Building height | load (CPU) **only where a source reports it** (agent, M7b); otherwise one height per type and the legend says "no load data". Never placeholder values |
  | Light | status: healthy lit, degraded amber and hatched, down dark with a red ring and smoke, unknown pale/grey |
  | Arcs with moving lights | dependencies, flowing towards the dependency; red and congested where the target is down (motion stops with reduced motion) |
  | Coloured strip in a district | a Docker network inside a host |

  No decorative buildings. Labels keep a constant screen size: in the overview only
  districts, hosts and resources that need attention; nearby all of them.
- **Layout:** a pure, deterministic function like ADR 0008: districts in a grid in
  natural order, buildings in rows by layer (edge → proxy → service → data → infra),
  dense districts get a second row instead of overlapping. Unit-tested invariants: same
  inventory → same city, no overlaps, every resource exactly once.
- **Themes:** Neon night (default), Miniature, Holo blueprint, Black and white, from one
  set of **theme tokens** for the console and the scene (colours, materials, lights,
  post-processing). A theme colours the whole console, not only the city. Chosen per
  user (stored with the account; Settings → Appearance and the account dialog); an
  administrator sets the installation's default. Miniature and Black and white are the
  light themes; a light system preference suggests them on first use.
- **Every theme must pass the same checks**, as tests: WCAG AA contrast of text tokens;
  status distinguishable without colour (shape, ring, hatching, light) and under
  deuteranopia/protanopia simulation of the status tokens; the performance budget; one
  screenshot per theme attached to the end-to-end report (no pixel comparison, ADR 0008).
- **Rendering:** instanced meshes per building type and status, rendering on demand
  except while something animates; post-processing (bloom, tilt-shift) only in themes
  that use it, off with reduced motion or below the frame budget. Measured with
  `?perf=300&view=city` like ADR 0008.
- **New dependency:** `@react-three/postprocessing` (MIT) for bloom and depth of
  field. Nothing else new; no server changes besides storing the user's theme.

## Consequences

- The design system (ADR 0007) gains three themes beside the dark default; the Ember
  accent stays for interaction in every theme.
- Height carries information only with load data (M7b); until then the city is honest
  but flatter.
- Two 3D views to maintain; both share layout helpers, selection and menus.
- The screenshots in the docs need a set per theme.

## Open for the maintainer

1. Is the City the default 3D view, or does Topology stay the default with the City
   one click away?
2. Districts per **zone** (proposed; zones are what users model in 2a) or per host?
3. Theme per user plus an installation default (proposed), or only per installation?
