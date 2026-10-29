import { QueryClient } from "@tanstack/react-query";

import type { Role, SessionInfo } from "../api/client";

export function session(role: Role = "admin"): SessionInfo {
  return {
    authenticated: true,
    username: role === "admin" ? "admin" : role,
    role,
    csrf_token: "csrf-for-tests",
    setup_required: false,
    setup_token_required: false,
    setup_open_seconds: 0,
    pending_second_factor: false,
    needs_second_factor: false,
  portal_refused: false,
  via_portal: false,
  sso_name: null,
  };
}

/** A query client for tests, signed in with `role` (no request for the session). */
export function signedIn(role: Role = "admin"): QueryClient {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["session"], session(role));
  return client;
}
