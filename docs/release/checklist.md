# Release checklist

A release (tag, images, making the repository public) happens only with the
maintainer's explicit approval. The workflow "Release" (`.github/workflows/release.yml`)
does the rest once the tag is pushed.

Decided 2026-12-18 (maintainer): v1.0.0 is the first public release, with both images
on ghcr.io: the console (`ghcr.io/rallehoii/nexus3d`, amd64 and arm64) and the agent
(`ghcr.io/rallehoii/nexus3d-agent`, amd64, arm64 and armv7), signed with cosign, with
an SBOM and build provenance. `docker-compose.yml` pulls the console image; building
from the checkout goes through `docker-compose.build.yml`.

## Before tagging (on `dev`)

- [ ] CI green in every job (run it by hand: Actions → CI → Run workflow on `dev`).
- [ ] `docs/STATUS.md` is up to date; open known issues are listed.
- [ ] `CHANGELOG.md`: the "Unreleased" heading becomes `## X.Y.Z (YYYY-MM-DD)`. The
      workflow refuses a tag without that section and uses it as the release notes.
- [ ] Version `X.Y.Z` in `backend/pyproject.toml` (a pre-release as `X.Y.Zrc1`) and
      `web/package.json` (`X.Y.Z-rc.1`); `uv lock` after the change. The workflow
      refuses a tag that disagrees.
- [ ] Threat model reviewed for changes since the last release.
- [ ] Dependencies: no known vulnerabilities (`uvx pip-audit`, `pnpm audit`,
      `govulncheck ./...` in `agent/`), licenses permissive.
- [ ] Quickstart verified from a fresh clone on the maintainer's machine (demo in
      under 5 minutes).
- [x] Contact address in `CODE_OF_CONDUCT.md` (contact@ralphelkhoury.ch, 2026-12-19).

## Release (maintainer)

- [ ] The first time only, **before the tag**: both packages on ghcr.io (Your profile →
      Packages → `nexus3d` and `nexus3d-agent` → Package settings → Change visibility)
      set to **public** and linked to the repository. They exist since the first run
      of "Images" (2026-12-18). Otherwise `docker compose up -d` from the quickstart
      answers "unauthorized" (live test 2026-12-19). Check signed out:
      `docker logout ghcr.io && docker pull ghcr.io/rallehoii/nexus3d:main`.
- [ ] Approve; `main` fast-forwarded to `dev`.
- [ ] Tag and push: `git tag -s vX.Y.Z -m "Nexus3d X.Y.Z" && git push origin vX.Y.Z`
      (or create the tag with a new release in GitHub's web interface, on `main`).
- [ ] The workflow "Release" is green: images `X.Y.Z`, `X.Y`, `X` and `latest`, and
      the GitHub release with the notes.
- [ ] Signed out, `docker pull ghcr.io/rallehoii/nexus3d:X.Y.Z` and
      `ghcr.io/rallehoii/nexus3d-agent:X.Y.Z` work.

## Going public (once, with v1.0.0)

- [ ] Settings → General → Danger zone → Change visibility → public.
- [ ] Settings → Code security → Private vulnerability reporting: on (`SECURITY.md`
      refers to it); Dependabot alerts: on.
- [ ] Settings → Branches → a rule for `main`: pull request or fast-forward only by
      the maintainer, status checks of the workflow "CI" required, no force push.
- [x] About (the gear next to it): description and topics (set 2026-12-19).
- [ ] Settings → General → Social preview → Edit → upload
      `docs/screenshots/city-neon.png` (only once the repository is public).

## After

- [ ] Next development version on `dev` (`X.Y+1.0.dev0` and `X.Y+1.0-dev.0`), a new
      "Unreleased" section in `CHANGELOG.md`.
