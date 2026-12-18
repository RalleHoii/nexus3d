# Security Policy

Nexus3d connects to real infrastructure, so security reports are taken
seriously.

## Reporting a vulnerability

**Do not open a public issue.** Use GitHub's private vulnerability reporting:
*Security* tab of this repository → *Report a vulnerability*.

Please include affected version or commit, steps to reproduce, and impact.
You can expect an acknowledgement within 7 days.

## Scope

Of particular interest:

- Any way the diagnosis workflow or a connector can **modify** infrastructure.
- Ways to make a diagnosis tool reach targets outside the configured inventory
  (e.g. SSRF), or to escape its argument validation or budgets.
- Leakage of credentials or secrets into evidence, logs, the UI or LLM requests.
- Prompt injection that changes which tools run or their arguments.
- Authentication bypass, XSS through displayed logs or metadata.

## Supported versions

| Version | Security fixes |
|---|---|
| 1.x, the latest release | yes, as a patch release (1.0.1, 1.0.2, ...) |
| older releases | no: update to the latest 1.x |

Fixes are announced in the release notes and, for anything serious, as a GitHub
security advisory.
