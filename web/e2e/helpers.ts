import { createHmac } from "node:crypto";

import type { Page } from "@playwright/test";

export const ADMIN = { username: "admin", password: "e2e-password-0123456789" };
export const SETUP_TOKEN = "e2e-setup-token-0123456789";
export const AUTH_FILE = "test-results/.auth/admin.json";
/** Ports of the local SMTP and webhook sink (backend/tests/smtp_sink.py). */
export const SINK = { smtp: 8766, http: 8767, webhook: 8768 };

/** State-changing API call with the session's CSRF token, outside the UI. */
export async function apiCall(
  page: Page,
  method: "PUT" | "POST" | "DELETE",
  path: string,
  data?: unknown,
): Promise<void> {
  const session = (await (await page.request.get("/api/v1/auth/session")).json()) as {
    csrf_token: string | null;
  };
  const response = await page.request.fetch(path, {
    method,
    headers: { "X-CSRF-Token": session.csrf_token ?? "" },
    data,
  });
  if (!response.ok()) throw new Error(`${method} ${path}: HTTP ${String(response.status())}`);
}

/** POST with the session's CSRF token, outside the UI; the JSON answer. */
export async function apiPost<T>(page: Page, path: string, data?: unknown): Promise<T> {
  const session = (await (await page.request.get("/api/v1/auth/session")).json()) as {
    csrf_token: string | null;
  };
  const response = await page.request.post(path, {
    headers: { "X-CSRF-Token": session.csrf_token ?? "" },
    data,
  });
  if (!response.ok()) throw new Error(`POST ${path}: HTTP ${String(response.status())}`);
  return (await response.json()) as T;
}

/** RFC 6238 (SHA-1, 6 digits, 30 s), as an authenticator app computes it. */
export function totp(secret: string, step = Math.floor(Date.now() / 30_000)): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secret.replace(/[\s=]/g, "").toUpperCase()) {
    bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  }
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const mac = createHmac("sha1", key).update(counter).digest();
  const offset = (mac[mac.length - 1] ?? 0) & 0x0f;
  const value = mac.readUInt32BE(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}
