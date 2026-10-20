# 0001: Modular monolith, single deployable

Status: accepted (2026-10-20)

## Context

Nexus3d targets self-hosters running a handful to a few hundred resources on
several machines. It must install in minutes and be maintainable by a very small
team. Data volume (inventory, diagnosis runs, evidence, audit) is small.

## Options

1. Microservices (API, diagnosis worker, connector workers) with a message broker.
2. Modular monolith with in-process background tasks.

## Decision

Option 2. One backend process and one container image. The frontend is built to
static files and served by the backend.

Modules: `api`, `inventory`, `incidents`, `diagnosis`, `tools`, `llm`,
`connectors`, `audit`, `auth`. Boundaries are enforced with import-linter:

- `diagnosis` never imports `connectors`; infrastructure data flows only through
  the `tools` registry.
- `llm` never imports `connectors`, `tools` or `diagnosis`.
- `connectors` import no other Nexus3d module.
- `api` never imports `connectors`.

Background work (diagnosis runs, syncs) uses asyncio tasks with persisted state.
On start-up, runs left in `running` are marked `failed` with reason `interrupted`.
Real-time updates use Server-Sent Events.

## Consequences

- No broker, cache or second service to operate.
- Single instance only; horizontal scaling is out of scope for now.
- Adding runtime infrastructure requires a new ADR.
