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
- Modelling by hand (ADR 0017): `runs_on`, `connects_to` and `member_of` next to
  `depends_on`; connect in the views (menu, `C`, palette, drag in 3D) with the fitting
  type preselected; templates for a Docker host with containers, Proxmox with VMs and
  a router with switches and access points; zones as objects (colour, description,
  parent; rename everywhere, delete into another zone); tags; networks with subnet
  and VLAN; the list view as a sortable table with bulk zone, tag and delete and Undo.
- AI provider presets (ADR 0019): Anthropic, OpenAI, OpenRouter, Gemini, Mistral,
  Ollama, LM Studio, vLLM, each saying where the data goes; OpenRouter can be limited
  to providers without data retention (`NEXUS3D_LLM_REQUIRE_ZDR`).
