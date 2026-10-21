import type { Page } from "@playwright/test";

export const ADMIN = { username: "admin", password: "e2e-password-0123456789" };
export const SETUP_TOKEN = "e2e-setup-token-0123456789";
export const AUTH_FILE = "test-results/.auth/admin.json";

/** State-changing API call with the session's CSRF token, outside the UI. */
export async function apiCall(
  page: Page,
  method: "PUT" | "DELETE",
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
