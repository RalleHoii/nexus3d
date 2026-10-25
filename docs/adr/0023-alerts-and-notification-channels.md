# 0023: Alerts and notification channels

Status: accepted (2026-10-23, proposed 2026-10-22); direction approved in the phase 2 plan
(`docs/phase-2/01-plan.md` §6, decision 4: e-mail, Discord, Telegram and Slack first)

## Context

Nexus3d notices outages, but only someone looking at the console learns about them.
Self-hosters expect a message on the phone or in a chat (Uptime Kuma, Alertmanager).
Every message leaves the host, so what is sent, to whom, and with which credentials
must be as tight as the rest of the console. Nexus3d already groups failures over
their dependencies into one incident (ADR 0009): one alert per incident is built-in
suppression of follow-up alerts.

## Decision

### Rules and alerts

- An administrator defines **rules**. A rule has a trigger, a scope, the channels it
  sends to and its timing:

  | Trigger | Fires while | Key (one alert per) |
  |---|---|---|
  | `incident` | an open incident has a failing member in the scope | incident |
  | `source` | a source cannot be read (its last sync failed) | source |
  | `certificate` | a certificate in the scope is degraded (expires within 14 days) or down (expired) | certificate |

  The scope is everything, or zones (child zones included), resources, or tags. "Status
  of a resource, zone or tag" is an `incident` rule with that scope: the message is
  still one per incident.
- Timing per rule: a **delay** before the first message (default 2 minutes, against
  flapping: a condition gone before the delay ends sends nothing), an optional
  **repeat** interval while it lasts, and a **resolved** message (on by default). An
  incident that gets worse (degraded to down) sends one more message.
- An **alert** is the state of one rule and key: pending, firing, resolved. Open alerts
  are shown under a bell in the console; operators acknowledge them (no more repeats)
  and the audit log records who did.
- **Silences** (maintenance windows) mute a zone or a resource for a limited time (at
  most 7 days), with a reason; who set or ended one is audited. A silenced alert fires
  in the console without a message; when the silence ends while it still fires, the
  message goes out then. Operators set silences in their area (ADR 0020); a silence
  mutes only alerts that lie wholly within the area of whoever set it, so an operator
  cannot mute an outage that reaches into zones it does not see. Getting worse while
  silenced is told when the silence ends.
- Alerts are evaluated after every sync and every 15 seconds, on stored data only.
  Delivery runs in the background, three attempts with back-off, each recorded with its
  outcome as a code, never the receiver's answer. Messages of one alert reach a
  channel in order, and worse, repeat and resolved messages go only to channels that
  received the alert itself.

### Channels

- **E-mail (SMTP)**: host, port, TLS (`starttls`, `tls` or `none`), sender, up to 10
  recipients, optional user and password. Without TLS no password is accepted, so
  credentials never travel in plain text; certificates are always verified. A stored
  password is used only with the server, port, TLS mode and user it was entered for;
  changing one of them needs the password again.
- **Discord** and **Slack**: an incoming webhook URL. Only `https://discord.com`,
  `https://discordapp.com` (path `/api/webhooks/…`) and `https://hooks.slack.com`
  (path `/services/…`) are accepted. Slack-compatible servers on the operator's own
  network (Mattermost, Rocket.Chat) are allowed only for hosts the operator lists in
  `NEXUS3D_ALERT_WEBHOOK_HOSTS`; for those, plain `http` is accepted too.
- **Telegram**: a bot token and a chat id; messages go only to `https://api.telegram.org`.
- Only administrators create, change, test and delete channels and rules.
- **Channel secrets** (webhook URLs, the bot token, the SMTP password) are write-only:
  sealed with the vault (ADR 0022), bound to their channel, never returned, logged or
  exported (the HTTP client's request log is off). A form shows only whether one is
  set. Webhook URLs and tokens are printable ASCII without spaces.
- **What a message contains**: the rule's name, the state (firing, worse, resolved),
  the incident title, the source or resource name, the status, the zone and the time.
  Never logs, evidence, attributes or addresses. Names come from the infrastructure and
  are untrusted: messages are plain text (Telegram without parse mode, e-mail
  `text/plain`), Discord and Slack get markdown and mentions escaped and no mention is
  ever resolved (`allowed_mentions` empty), header values lose line breaks.
- Simulated incidents send messages too, marked `[simulated]`, so alerts can be tried
  with the demo.

## Consequences

- One message per incident, not per resource; a resource that flaps faster than the
  delay sends nothing.
- Nexus3d now sends data out: names, statuses and zones reach the chat or mail
  provider of the administrator's choice. This is the only outbound traffic besides
  probes and the AI assistant, and it is opt-in.
- ntfy, Gotify, Pushover, Teams and a signed generic webhook follow later (§6 of the
  plan).
- Delivery state lives in the database; a restart loses no alert, but at most one
  attempt that was running.

## Addendum 2026-10-25: ntfy, Gotify and links (approved by the maintainer)

- **ntfy**: the topic's address is a setting (`https://ntfy.sh/<topic>`, shown to
  administrators), an access token is optional and sealed like every channel secret.
  On ntfy.sh anyone who knows a topic reads it; the form says so. Sent as JSON to the
  server's root (so names in the title need no header encoding), without ntfy's
  markdown flag: plain text.
- **Gotify**: the server's address is a setting, the app token is required, sealed and
  sent in `X-Gotify-Key` (never in the URL); `contentType: text/plain`.
- **Where they may send**: ntfy.sh over HTTPS; any other host only when the operator
  lists it in `NEXUS3D_ALERT_WEBHOOK_HOSTS` (then also plain HTTP), as for
  Slack-compatible servers. No credentials, query or fragment in the address. A stored
  token goes only to the address it was entered for: a new address needs it again.
- **Links**: with `NEXUS3D_PUBLIC_URL` set by the operator, a message ends with a link
  to its incident (or the resource of a certificate) in the console. Built from that
  address and an id only, nothing from the infrastructure; ntfy and Gotify open it
  when the notification is tapped. The console checks access as for any visit.
