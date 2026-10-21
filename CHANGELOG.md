# Changelog

## Unreleased (planned 0.1.0)

First version for self-hosters.

- 3D topology and full 2D list of the inventory; incidents, timeline and fault
  simulation on a fictional demo scenario.
- Read-only, evidence-based investigations: rule-based report with cited evidence and
  an optional AI assistant (Anthropic or OpenAI-compatible local models) under the same
  checks; audit log of every check.
- Local accounts with sessions, CSRF protection and sign-in throttling.
- Sources: HTTP/DNS/TLS probes of declared endpoints; Docker hosts through a socket
  proxy with an exact read allowlist.
- One container and a `docker compose` setup.
- Setup assistant and settings in the console (ADR 0015).
- Inventory by hand with HTTP/TCP checks and dependencies across sources; export and
  import of the configuration, also from the command line through stdin and stdout
  (ADR 0016). Imported documents read only plain YAML types: `0x1F`, `1:30` and dates
  stay text.
- Work in the views: "+ Add" (N), context menus in the list and the 3D view, editing
  in the detail panel, delete with Undo (Ctrl/⌘+Z), a command palette (Ctrl/⌘+K) and
  keyboard shortcuts (?); a setup assistant in four steps.
