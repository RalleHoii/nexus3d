# 0018: City view and themes

Status: accepted (2026-10-23, proposed 2026-10-22). The maintainer left the open
questions to Claude (2026-10-23: "choose a default that suits every user"); the
answers and what the build changed are at the end. Direction approved in `docs/phase-1/01-plan-agent-und-stadt.md` §6 (decision 3: city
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

## Decisions of 2026-10-23 and what the build changed

1. **The City is the default 3D view**; the last choice (City, Topology, List) is kept
   per browser, the audit log is not a place to start from. Without WebGL: the list.
2. **Districts per zone** (what users model since 2a); resources without one in the
   "cross-zone" district.
3. **Theme per account plus an installation default** (Settings → Appearance, also for
   the sign-in page). Without either: Neon night, the maintainer's choice of
   2026-10-21; a light system preference is only suggested in the theme choice, not
   applied.

Changed from the draft while building, for the reasons given:

- **Floors and annexes** are not built: stacked floors cannot be selected one by one
  and become unreadable in dense districts. `runs_on` and `member_of` are lines on the
  ground; buildings stand in rows by layer as in the topology.
- **No post-processing dependency** (`@react-three/postprocessing` is not added): the
  night themes get lit windows from one shared texture and emissive edges, which
  reads as "lit" without a second render pass on integrated graphics.
- **Smoke** over a failed building is left out; it is dark, red-edged and has a red
  ring that pulses (still with reduced motion: no pulse).
- **Rendering:** one mesh per building part (no instancing yet), rendered on demand;
  frames run only while something moves (a failure's ring, the lights on the arcs of
  the selection or the focus). Lights flow only on those arcs, not on every one.
- **Labels:** up to 40 resources all; above, hosts and what needs attention from
  afar, the rest when the camera is near.
- Light themes render without tone mapping, so paper stays white.

Measured in the development container with software rendering (no GPU), 300
resources: topology 10 fps, city 4 fps. A measurement on a real integrated GPU is
still open (as for ADR 0008); if the city misses the budget there, instancing the
buildings per type and status is the next step.

## Upgrade of 2026-10-23 (maintainer: "the city still looks boring and not 3D")

The first build read as a wire diagram: small buildings on thin plates, an empty
background, no shadows, a steep camera. Changed, and open to the maintainer's veto:

- **Streets and blocks:** districts are raised blocks (darker sides, the zone's outline)
  between streets with faint lane lines; lamps line the blocks (two instanced meshes);
  a sky gradient per theme meets the fog at the horizon.
- **Buildings** are larger, with roof units, bands, a gallery, beacons and lit signs.
  **Height grows with what depends on a resource** (up to 2.2 times its type's height),
  so the hubs of the inventory stand out; it still shows no load.
- **Light:** a sun with soft shadows; in the night themes, glow (bloom) on windows,
  lamps and lanterns, and a vignette. This **reverses "no post-processing dependency"**
  above: `@react-three/postprocessing` (MIT) and `postprocessing` (Zlib) are added.
  Effects are a choice in the legend (Auto, Shadows and glow, Plain), kept per browser;
  Auto starts with effects and drops to Plain for the session when consecutive frames
  are slow (pauses of on-demand rendering do not count). Shadows are drawn again only
  when layout, status, filter or theme change (every frame only while buildings rise);
  see-through and filtered-out buildings cast none. The light themes get shadows but
  no post-processing pass; the night themes get glow, a vignette and their tone
  mapping (ACES) as without effects.
- **Camera** at 30° instead of 40°, so buildings show their sides.
- **On the first view** the buildings rise out of the ground within about two seconds
  (not with reduced motion), and again when the console switches between a light and a
  dark theme; a resource that arrives later rises in 0.8 seconds.
- **Labels:** hosts and what needs attention from afar, the rest nearby or on hover,
  for every city size.

Measured with software rendering, 300 resources (review): draw calls per frame 1025
before the upgrade, 1385 Plain (+35 %, mostly the roof details, not the blocks and
lamps), 2328 with shadows before they were drawn only on change; Plain 3 fps (was 4).
Idle cities draw nothing; a real-GPU measurement is still open, and instancing remains
the next step if the budget is missed there.

### Addendum 2026-10-24: load (M7b)

Load is now reported: CPU and memory of running containers read through an agent
(one-shot stats, ADR 0025), and fictional values in the demo. After each sync, in the
background and never in the way of the status or of a single check, the console asks
at most 64 containers a server, two at a time (the agent keeps slots free for logs and
lists), within 15 seconds; the next reading starts where this one left off, and what
was not read keeps its last reading. CPU comes from two readings a sync apart.

Height keeps meaning what depends on a resource, so load shows as a **column of light
on the building's front**: the share of its **host's cores** in use (Docker's stats do
not carry a container's own CPU limit, and the agent does not inspect containers), in
the theme's steel colour, in coral from 85 %, apart from status and selection colours.
The detail panel lists CPU and memory; the memory limit is the container's own, or the
host's memory without one, as `docker stats` shows it. Buildings without a measurement
have no column, and the legend speaks of columns only when one is shown.

Readings are kept in memory only (`GET /api/v1/load`, in the user's area, none older
than four sync rounds, at least 3 minutes); a server that cannot be read shows none;
a socket proxy (ADR 0014) cannot read stats, so only agents report load.

### Addendum 2026-10-24: clarity (maintainer: "too see-through, connections unclear")

- District tops are solid and take 14 % of the zone's colour; the Neon night district
  is lighter against the ground.
- Dependencies are tubes with an arrowhead at what is needed (one merged geometry per
  kind), more opaque; lines stay only for dimmed arcs and the ground relations.
- Unknown buildings are pale but nearly solid (0.9); Holo blueprint stays see-through
  but denser (0.62).
- The load column has a colour of its own per theme, apart from arcs, status and
  selection.

## Addendum (2026-10-30, maintainer's report from a real homelab)

With six Docker and Proxmox sources and no zones, the city was one district of about a
hundred buildings, every Compose network a labelled building with a line from each of
its containers, and the lines from every container to its host made a net. Decided at
the maintainer's request:

- **Districts:** resources without a zone stand in a district per source (labelled
  "<source> · no zone"), after the zones. Only drawn so: their zone, and so who sees
  them (ADR 0020), is unchanged.
- **Networks** are left out of the city unless "Show networks" is ticked in the legend
  (kept in this browser); the list and the topology show them.
- **Lines on the ground** (runs on, member of) within one district are drawn only for
  the selection or focus; between districts always.
- **Labels:** from afar only hosts, failures (down, degraded) and the selection
  ("unknown" is no failure: a network, a device without a check); where labels would
  cover each other the more important one stays (selection, down, degraded, district,
  host, the rest).

## Addendum (2026-11-03, maintainer's homelab test): what runs on what

With a Proxmox node, its LXC and the Docker hosts on them, the city showed a heap of
containers by type, without telling which guest they run on. Decided at the
maintainer's request:

- **The tree** comes from the `runs_on` relations alone (`topology/hierarchy.ts`): node
  → guest (LXC, VM) → containers, the Docker host being the guest itself since the
  merge (ADR 0017 addendum of 2026-11-03). One parent each (the first relation by id),
  cycles broken; city, topology and list use the same tree.
- **City:** a node is the district (a zone with several nodes gets one per node, named
  after it); each guest is a **block** on a low plate with its name as a label that is
  always shown (where labels would cover each other it stays; only the selection's goes
  first); the containers stand in their guest's block, guest first, then by Compose
  project (`com.docker.compose.project`), type and name. A guest without Docker is a
  block of one building; a Docker host of its own (no Proxmox) is a block when it shares
  its district. Blocks are sorted by size, largest first, in shelves about as wide as
  deep; the gap between blocks (2.6) is clearly larger than between buildings. What runs
  on nothing and carries nothing (websites, DNS records, certificates, devices, the node
  itself) stands in rows by layer as before, so the websites keep a district of their
  own, joined to what they depend on by arcs. A district that is one host with what runs
  on it (the demo, a Docker host of its own zone) is no block in itself: its rows stay
  by layer. A node is something guests run on: a resource of a Proxmox source with
  something on it, or one whose guests carry something or are VMs.
- **Topology:** within a row, a guest's containers stand next to it (sorted by the
  chain of what they run on); without `runs_on` the order is by type and name as before.
- **List:** a tree that folds (node → guest → container), most urgent branch first;
  the first level, the way to the selection and branches with a failure are open, the
  rest folded with "N on it" and "N failing on it". Without `runs_on`, a flat list as
  before. The table view stays flat (sorting and bulk actions).
- Deterministic as before; tests with the homelab example (one node, eight LXC, five
  with Docker, 45 containers): districts, block order and sizes, no overlap of
  buildings or blocks, every building inside its block, order independent of the input.
