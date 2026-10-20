# Status

_Last updated: 2026-10-20_

## Current milestone: M0 Foundation

Done:

- Phase 0 analysis, plan and master prompt v2 (`docs/phase-0/`), decisions recorded.
- Apache-2.0 license, README, CONTRIBUTING (DCO), SECURITY, CODE_OF_CONDUCT, AGENTS.md.
- Backend skeleton (`backend/`): FastAPI, `GET /api/v1/health`, settings with
  loopback default, module packages with import-linter contracts.
- Frontend skeleton (`web/`): Vite + React + TS strict, shows backend health.
- `make setup | dev | check`, GitHub Actions CI (backend, web, gitleaks).
- ADRs 0001–0006.
- CI green on GitHub (run 1 on `dev`, commit e9baf8e).

Open:

- Maintainer: set default branch to `main`, set repository to private until v0.1,
  then delete the stale `claude/sharp-fermat-pndwxy` branch.
- Create `main` from `dev`: approved by the maintainer, but pushing to `main` was blocked by
  the cloud session's permission check; needs a permission rule or a manual push.

## Next milestone: M1 Domain model, mock connector, API v1

See `docs/phase-0/01-analyse-und-plan.md` §7.

## Before the first public release (v0.1)

- Add a contact address to `CODE_OF_CONDUCT.md`.
- Enable GitHub private vulnerability reporting (referenced in `SECURITY.md`).
- Threat model in `docs/security/`.
- Make the repository public (maintainer approval).

## Known issues

- No Docker daemon in the cloud dev container: Compose and the Docker connector
  can only be tested in CI or locally.
