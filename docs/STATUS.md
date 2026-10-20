# Status

_Last updated: 2026-10-20_

## Done

### M0 Foundation

- Phase 0 analysis, plan and master prompt v2 (`docs/phase-0/`), decisions recorded.
- Apache-2.0 license, README, CONTRIBUTING (DCO), SECURITY, CODE_OF_CONDUCT, AGENTS.md.
- Backend and frontend skeletons, `make setup | dev | check`, GitHub Actions CI (backend, web,
  API contract, gitleaks).
- ADRs 0001–0007 (0007: design system based on the maintainer's visual language).

### M1 Domain model, mock connector, API v1

- Domain vocabulary (`nexus3d.domain`), UUIDv7 ids, injectable clock.
- SQLite (WAL) via SQLAlchemy 2 + Alembic; foreign keys are disabled during migrations so
  table rebuilds cannot cascade-delete data.
- Read-only connector interface with capability declaration; only declared capabilities are
  called. Mock connector with a fictional 25-resource demo scenario (3 zones).
- Inventory sync: stable ids, removal tracking, unreported signals dropped, resources of
  unconfigured sources retired, connector output validated before writing, 60 s time limit
  per source, failures stored as coarse error codes only (details in server logs).
- Staleness: observations older than their TTL are served as `unknown`/`stale`; observations
  from the future are clamped to the collection time.
- API v1: `/sources`, `/resources` (type/status/zone filters, cursor pagination),
  `/resources/{id}`, `/relations`, `/topology`; RFC 9457 problem details everywhere.
- OpenAPI document (`backend/openapi.json`) and generated TS types (`web/src/api/schema.ts`),
  checked in CI (`make check-api`).
- Independent review by a subagent; all must-fix findings addressed with tests (43 tests).

## Next milestone: M2 Console, 2D list, 3D topology

See `docs/phase-0/01-analyse-und-plan.md` §7.

## Open (maintainer)

- Create `main` from `dev` (approved, but the cloud session's permission check blocked the
  push), set it as default branch, set the repository to private until v0.1, then delete the
  stale `claude/sharp-fermat-pndwxy` branch.

## Known issues and decisions pending

- **Authentication is not implemented yet.** The backend binds to 127.0.0.1 by default.
  Local admin login must land before the first real connector (planned together with the
  audit log in M4).
- Relations declared by the user (M6) and discovered by a connector share the unique key
  `(from, to, type)`; the merge rule must be decided before declared relations exist.
- No Docker daemon in the cloud dev container: Compose and the Docker connector can only be
  tested in CI or locally.
- `openapi-typescript` declares a peer dependency on TypeScript 5; it works with 6.0.

## Before the first public release (v0.1)

- Add a contact address to `CODE_OF_CONDUCT.md`.
- Enable GitHub private vulnerability reporting (referenced in `SECURITY.md`).
- Threat model in `docs/security/`.
- Make the repository public (maintainer approval).
