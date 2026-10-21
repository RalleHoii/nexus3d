# Release checklist

A release (tag, image, making the repository public) happens only with the
maintainer's explicit approval.

Decided for v0.1 (2026-10-21): the tag `v0.1.0` is made when the repository goes
public. No container image is published for v0.1; users build it from the repository
(`docker compose up --build`, Coolify). Publishing an image (ghcr.io) is decided with
the next release.

## Before tagging

- [ ] `dev` is green in CI (backend, web, API contract, E2E, docker, compose, secrets).
- [ ] `docs/STATUS.md` is up to date; open known issues are listed.
- [ ] `CHANGELOG.md` has the release notes.
- [ ] Version set in `backend/pyproject.toml` and `web/package.json`.
- [ ] Threat model reviewed for changes since the last release.
- [ ] Dependencies: no known vulnerabilities (`uv`/`pnpm` audit), licenses permissive.
- [ ] Quickstart verified from a fresh clone (`docker compose up -d --build`, demo
      in under 5 minutes) on the maintainer's machine.
- [ ] Contact address in `CODE_OF_CONDUCT.md`; private vulnerability reporting
      enabled in the repository settings (`SECURITY.md` refers to it).

## Release

- [ ] Maintainer approves; `main` fast-forwarded to `dev`.
- [ ] Tag `vX.Y.Z` on `main`, GitHub release with the notes.
- [ ] Image published (if decided), tagged with the version, not only `latest`.

## After

- [ ] Version bumped to the next development version on `dev`.
