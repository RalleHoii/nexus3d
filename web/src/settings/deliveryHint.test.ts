import { expect, it } from "vitest";

import { deliveryHint } from "./deliveryHint";

it("explains every code the server sends", () => {
  const codes = [
    "telegram_token",
    "telegram_chat",
    "telegram_start",
    "telegram_blocked",
    "telegram_member",
    "telegram_rights",
    "telegram_supergroup",
    "rate_limited",
    "timeout",
    "connect",
    "not_allowed",
    "tls",
    "invalid_url",
    "no_secret",
    "encoding",
    "smtp_auth",
    "smtp_rejected",
    "smtp_no_starttls",
    "smtp",
    "error",
    "not_alerted",
    "gone",
  ];
  for (const code of codes) expect(deliveryHint("telegram", code), code).toBeTruthy();
});

it("reads an HTTP status by the kind of channel", () => {
  expect(deliveryHint("discord", "http_404")).toMatch(/webhook no longer exists/);
  expect(deliveryHint("gotify", "http_401")).toMatch(/access token/);
  expect(deliveryHint("slack", "http_503")).toMatch(/problem right now/);
  expect(deliveryHint("ntfy", "http_429")).toMatch(/slow down/);
  expect(deliveryHint("slack", "http_302")).toMatch(/redirect/);
  expect(deliveryHint("slack", "http_418")).toBeNull();
  expect(deliveryHint("slack", "<b>x</b>")).toBeNull();
});
