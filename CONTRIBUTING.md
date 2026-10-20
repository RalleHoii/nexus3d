# Contributing to Nexus3d

Thanks for your interest! The project is pre-alpha; expect large changes.

## Ground rules

- **Read-only is a hard boundary.** No change may add the ability to modify
  infrastructure, run arbitrary commands or read secrets that a diagnosis does
  not need. Changes to diagnosis tools, connector permissions or data sent to
  an LLM need an explicit review of the security impact.
- **No real infrastructure data** in code, tests, fixtures or screenshots. Use
  documentation ranges: IPs from `192.0.2.0/24`, `198.51.100.0/24`,
  `203.0.113.0/24` (RFC 5737) and domains under `.example` / `.test`
  (RFC 2606).
- Architecture decisions are recorded in [`docs/adr/`](docs/adr/). Propose a
  new ADR before changing one of them.

## Workflow

1. `make setup`, then `make dev`.
2. Keep changes small and focused. Add or update tests.
3. Run `make check` before pushing; CI runs the same checks plus a secret scan.
4. Write commit messages in English using
   [Conventional Commits](https://www.conventionalcommits.org/)
   (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`).

## Developer Certificate of Origin

All commits must be signed off, certifying the
[Developer Certificate of Origin 1.1](https://developercertificate.org/):

```sh
git commit -s -m "feat: ..."
```

This adds a `Signed-off-by: Your Name <you@example.com>` line. By signing off
you state that you have the right to submit the change under the project's
license (Apache-2.0).
