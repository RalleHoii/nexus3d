# Architecture Decision Records

Each ADR records one decision: context, options, decision, consequences.
Status is one of `proposed`, `accepted`, `superseded by NNNN`.
To change a decision, add a new ADR that supersedes the old one.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith, single deployable | accepted |
| [0002](0002-stack.md) | Python/FastAPI backend, Vite/React SPA frontend | accepted |
| [0003](0003-persistence.md) | SQLite; query metrics and logs live, persist evidence | accepted |
| [0004](0004-read-only-enforcement.md) | Read-only enforcement in layers | accepted |
| [0005](0005-llm-providers.md) | User-selectable LLM providers | accepted |
| [0006](0006-branching.md) | Two long-lived branches: `main` and `dev` | accepted |
| [0007](0007-design-system.md) | Visual design system | accepted |
| [0008](0008-topology-rendering.md) | 3D topology rendering and performance budget | accepted |
| [0009](0009-incidents-and-simulation.md) | Incident detection, timeline and fault simulation | accepted |
| [0010](0010-authentication.md) | Local authentication with session cookies | accepted |
| [0011](0011-tools-and-diagnosis.md) | Read-only tools, evidence and the deterministic diagnosis | accepted |
| [0012](0012-ai-assistant.md) | AI assistant in investigations | accepted |
| [0013](0013-sources-and-connectors.md) | Declared sources, probe and Docker connectors | accepted |
| [0014](0014-docker-proxy-allowlist.md) | Exact allowlist in front of the Docker API | accepted |
| [0015](0015-console-settings-and-setup.md) | Settings in the console and a setup assistant | accepted |
| [0016](0016-manual-inventory-and-export.md) | Inventory by hand, export and import | accepted |
| [0017](0017-modelling-by-hand.md) | Modelling by hand: typed relations, zones as objects, tags | accepted |
| [0018](0018-city-view-and-themes.md) | City view and themes | accepted |
| [0019](0019-ai-provider-presets.md) | AI provider presets and OpenRouter's zero data retention | accepted |
| [0020](0020-roles-groups-and-zone-scope.md) | Roles, groups scoped to zones, and accounts | accepted |
| [0021](0021-two-factor-authentication.md) | Two-factor authentication: TOTP, recovery codes, passkeys | accepted |
| [0022](0022-encrypted-secrets.md) | Secrets encrypted at rest | accepted |
| [0023](0023-alerts-and-notification-channels.md) | Alerts and notification channels | accepted |
| [0024](0024-inventory-proposals.md) | Inventory proposals from a description | accepted |
| [0025](0025-agent-and-protocol.md) | Nexus3d agent and its protocol | accepted |
| [0026](0026-assistant-chat-and-ai-switch.md) | Assistant chat and switching AI off | accepted |
| [0027](0027-device-discovery-through-the-agent.md) | Device discovery through the agent | accepted |
| [0028](0028-what-if-and-scenarios.md) | What if, and scenarios on the own inventory | accepted |
| [0029](0029-flapping.md) | Flapping: reopened incidents and a flapping mark | accepted |
| [0030](0030-history-and-retention.md) | History and retention | accepted |
| [0031](0031-proxmox-connector.md) | Proxmox connector | accepted |
| [0032](0032-update-notice.md) | Update notice | accepted |
| [0033](0033-sign-in-through-a-proxy-or-oidc.md) | Sign-in through a proxy (forward auth) and OIDC | accepted |
| [0034](0034-push-notifications.md) | Push notifications to browsers | accepted |
| [0035](0035-egress-rules.md) | Where Nexus3d connects on someone's word | accepted |
| [0036](0036-agents-in-other-networks.md) | Agents on servers in other networks | accepted |
