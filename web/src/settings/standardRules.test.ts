import { afterEach, expect, it, vi } from "vitest";

import { sendStandardAlerts, STANDARD_RULES } from "./standardRules";

afterEach(() => {
  vi.unstubAllGlobals();
});

function server(rules: { id: string; name: string; channel_ids: string[] }[]) {
  const calls: { method: string; url: string; body: Record<string, unknown> | null }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? (JSON.parse(init.body as string) as Record<string, unknown>) : null;
      if (method !== "GET") calls.push({ method, url, body });
      if (url === "/api/v1/auth/session") return Promise.resolve(Response.json({ csrf_token: "t" }));
      if (url === "/api/v1/alerts/rules" && method === "GET") {
        const full = rules.map((r) => ({
          ...r, enabled: true, trigger: "incident", scope: { kind: "all", values: [] },
          delay_seconds: 60, repeat_minutes: 30, notify_resolved: true,
        }));  
        return Promise.resolve(Response.json(full));
      }
      return Promise.resolve(Response.json({ id: "new" }, { status: method === "POST" ? 201 : 200 }));
    }),
  );
  return calls;
}

it("makes the three standard rules for a first channel", async () => {
  const calls = server([]);
  await sendStandardAlerts(["c1"]);
  expect(calls.map((c) => [c.method, c.url, c.body?.name, c.body?.trigger, c.body?.channel_ids])).toEqual([
    ["POST", "/api/v1/alerts/rules", "outages", "incident", ["c1"]],
    ["POST", "/api/v1/alerts/rules", "sources", "source", ["c1"]],
    ["POST", "/api/v1/alerts/rules", "certificates", "certificate", ["c1"]],
  ]);
  expect(STANDARD_RULES.every((r) => r.scope?.kind === "all" && r.notify_resolved)).toBe(true);
});

it("adds a further channel to the standard rules, keeps what was changed, leaves others alone", async () => {
  const calls = server([
    { id: "r1", name: "outages", channel_ids: ["c1"] },
    { id: "r2", name: "my-rule", channel_ids: ["c1"] },
    { id: "r3", name: "sources", channel_ids: ["c1", "c2"] },
  ]);
  await sendStandardAlerts(["c2"]);
  expect(calls.map((c) => [c.method, c.url, c.body?.channel_ids])).toEqual([
    ["PUT", "/api/v1/alerts/rules/r1", ["c1", "c2"]],
    ["POST", "/api/v1/alerts/rules", ["c2"]],
  ]);
  // The rule's own settings (as changed by hand) are kept.
  expect(calls[0]?.body).toMatchObject({ name: "outages", delay_seconds: 60, repeat_minutes: 30 });
});
