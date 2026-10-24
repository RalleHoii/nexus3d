# 0003: SQLite; query metrics and logs live, persist evidence

Status: accepted (2026-10-20); "no time series" changed by [ADR 0030](0030-history-and-retention.md) (2026-10-24).

## Context

Quick start must not require a database server. Nexus3d is not an observability
backend, but diagnoses must stay reproducible after the fact.

## Decision

- SQLite in WAL mode via SQLAlchemy 2 and Alembic migrations. PostgreSQL is not
  supported in v0.1 (avoids a second test matrix) but remains possible later.
- Persisted: sources, resources, relations, latest status per signal, incidents
  and their events, diagnosis runs, tool calls, evidence, findings, audit events,
  users.
- **Not persisted:** metric and log time series. They are queried live from
  connectors and cached briefly. Whatever a diagnosis uses is stored as immutable
  evidence (tool, source, resource, `observed_at`, `collected_at`, content hash).
- All timestamps are stored in UTC. Status older than the signal's TTL is served
  as `unknown` and flagged `stale`, never as current.

## Consequences

Simple install and backup (one file). Historical charts beyond what a source
provides are out of scope.
