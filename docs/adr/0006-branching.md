# 0006: Two long-lived branches: `main` and `dev`

Status: accepted (2026-10-20)

## Decision

- `dev` is the only working branch. All commits land there.
- `main` holds maintainer-approved states. It is updated by fast-forwarding to
  `dev` after explicit approval, typically at the end of a milestone.
- No other branches are pushed. Agents ignore auto-assigned session branches.
  Parallel agent work uses local worktrees that are merged into `dev` locally.
- No force-pushes to `main` or `dev`. Releases are tagged `vX.Y.Z` on `main`,
  only with approval.

## Consequences

Simple history and no branch sprawl. Until branch protection is available (it is
not on private repositories on GitHub Free), `main` is protected by convention.
