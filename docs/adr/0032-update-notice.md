# 0032: Update notice

Status: accepted (2026-10-25). Approved by the maintainer ("Du kannst all diese Ideen
umsetzen", for the list that named an update notice). The details are Claude's choice.

## Context

Self-hosters learn about new releases, security fixes among them, only if they look.
An update notice helps, but it makes the installation contact a third party, which
self-hosters rightly watch for. Until now Nexus3d contacted only what the operator
configured (probes, Docker, Proxmox, agents, alert channels, an AI provider).

## Decision

- **Opt-in.** Off by default; administrators switch it on under Settings → Security,
  or the operator fixes it with `NEXUS3D_UPDATE_CHECK=true|false`.
- **One fixed request.** Once a day, `GET
  https://api.github.com/repos/RalleHoii/nexus3d/releases/latest`, without cookies,
  credentials, version or any id (`User-Agent: Nexus3d`). Redirects are not followed;
  the proxy from the environment is used (nothing secret is sent); 10 s, 256 KiB.
  GitHub learns that this address asked, nothing else.
- **The answer is untrusted.** Only `tag_name` of the form `v1.2.3` and, as the link,
  `html_url` when it is a release page of this repository (otherwise the releases
  page); drafts and pre-releases are ignored. A failed request keeps what was known.
- **What people see.** Administrators get "0.2.0 is out" in the header, a link to the
  release page (opened without referrer); Settings → Security shows this version, the
  latest and when it last asked. Nothing is installed or downloaded: updating stays
  `git pull && docker compose up -d --build`, with the copy before the upgrade.
- Its own module (`nexus3d.updates`), which an import contract keeps from reaching
  sources, connectors, tools, alerts, agents, the chat or the API.

## Consequences

- One more outbound request, only when switched on, documented in the threat model.
- No release exists yet: until then the check finds none and shows nothing.
