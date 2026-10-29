# 0034: Push notifications to browsers

Status: accepted (2026-10-29). Approved by the maintainer ("Du kannst all diese Ideen
umsetzen", for a list that named browser push). The details are Claude's choice.

## Context

The bell can show a notification while the console is open in a tab (since
2026-10-25). People also want to hear about a new incident with the console closed,
on a laptop or a phone, without setting up a chat channel. Browsers offer the Push API:
the browser registers with its vendor's push service (Google for Chrome and Edge,
Mozilla, Apple, Microsoft) and gives the page an address there; a server posts
encrypted messages to that address.

## Decision

- **Opt-in per browser:** the bell's "Notify me in this browser" subscribes the
  browser (service worker `/sw.js`, which shows notifications and caches nothing).
  Browsers without the Push API keep the in-tab notification.
- **Only the browsers' push services:** a subscription's address must be https at
  `fcm.googleapis.com`, `updates.push.services.mozilla.com`,
  `push.services.mozilla.com`, `web.push.apple.com`, `*.push.apple.com` or
  `*.notify.windows.com`, default port, no credentials; anything else is refused, so a
  browser cannot make the console post elsewhere. Ten browsers per account.
- **End-to-end encrypted** for the browser (RFC 8291, `aes128gcm`), signed for the push
  service with the console's VAPID key (RFC 8292, ES256), both with `cryptography`
  (no new dependency; `pywebpush` is MPL-2.0). The encryption is checked against the
  test vector of RFC 8291. The push service sees neither title nor link.
- **The VAPID key** is made on first use and sealed at rest (ADR 0022), resealed with
  the others. `NEXUS3D_PUBLIC_URL` is the VAPID subject (Apple needs a real one);
  without it `mailto:nexus3d@example.invalid`.
- **What is sent:** for each new incident (at most ten per evaluation; what was open
  at the start is not news), to each subscription whose account sees a member of it,
  the incident's title as that account may read it (ADR 0020), its severity and a link
  `/#/incident/<id>` that the service worker opens in this console only. A push
  service that answers 404 or 410 removes the subscription.
- Its own module `nexus3d.push` behind an import contract.

## Consequences

- Titles reach the browser through the vendor's push service, encrypted; the vendor
  learns that and when a message went to that browser.
- Not tried with every browser here: Chrome, Firefox, Safari and Edge use the same
  protocol, and the encryption matches the RFC's test vector.
