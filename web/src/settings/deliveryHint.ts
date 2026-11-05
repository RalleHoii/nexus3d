import type { AlertChannel } from "../api/client";

type Kind = AlertChannel["kind"];

/** What a delivery's error code means and what to do about it. The codes are fixed
 * (the server never passes on a receiver's own words), so is every text here. */
const HINTS: Record<string, string> = {
  telegram_token: "Telegram does not know this bot token. Copy it again from @BotFather (/mybots → API Token).",
  telegram_chat: "Telegram cannot find this chat. Check the id: groups start with -, supergroups and channels with -100.",
  telegram_start: "The bot may not write to you yet. Open the bot in Telegram and send it /start.",
  telegram_blocked: "You blocked the bot. Unblock it in Telegram and send it /start.",
  telegram_member: "The bot is not in this group or channel. Add it there (in a channel, as an administrator).",
  telegram_rights: "The bot may not post in this chat. Allow it to send messages (in a channel, make it an administrator).",
  telegram_supergroup: "The group became a supergroup and has a new id (it starts with -100). Enter the new id.",
  rate_limited: "The service asked to slow down. Try again in a minute.",
  timeout: "The service did not answer in time. Check that this server can reach the internet (DNS, firewall, proxy).",
  connect: "The service could not be reached. Check DNS, firewall and proxy settings of the server Nexus3d runs on.",
  not_allowed: "Nexus3d may not connect to this server's address. An administrator allows private networks or this machine under Settings → Security.",
  tls: "The secure connection failed: the server's certificate is not trusted, or it does not speak TLS on this port.",
  invalid_url: "The stored address is not valid. Enter it again.",
  no_secret: "The token or webhook URL is missing. Edit the channel and enter it.",
  encoding: "The message could not be encoded for this mail server.",
  smtp_auth: "The mail server refused the user name or password.",
  smtp_rejected: "The mail server refused the recipients.",
  smtp_no_starttls: "The mail server does not offer STARTTLS. Choose TLS (port 465), or None for a local relay.",
  smtp: "The mail server refused the message. Its log says why.",
  error: "Something unexpected failed; the server's log has the details.",
  not_alerted: "Not sent: the alert itself never reached this channel.",
  gone: "The channel or its rule was removed or turned off.",
};

const WEBHOOK: Record<string, string> = {
  "401": "The service refused the webhook. Create a new one and enter its URL.",
  "403": "The service refused the webhook. Create a new one and enter its URL.",
  "404": "The webhook no longer exists. Create a new one and enter its URL.",
};

const TOKEN: Record<string, string> = {
  "401": "The server refused the access token. Check or replace it.",
  "403": "The token may not publish here. Check its permissions.",
  "404": "The server knows no such address. Check the server address (and topic).",
};

export function deliveryHint(kind: Kind, code: string): string | null {
  const known = HINTS[code];
  if (known) return known;
  const status = /^http_(\d{3})$/.exec(code)?.[1];
  if (!status) return null;
  const own = kind === "ntfy" || kind === "gotify" ? TOKEN[status] : kind === "email" ? undefined : WEBHOOK[status];
  if (own) return own;
  if (status === "429") return HINTS.rate_limited ?? null;
  if (status.startsWith("5")) return "The service has a problem right now. Try again later.";
  if (status.startsWith("3")) return "The service answered with a redirect, which is not followed. Check the address.";
  return null;
}
