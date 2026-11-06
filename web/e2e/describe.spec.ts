import { expect, type Page, test } from "@playwright/test";

import { apiCall, SINK } from "./helpers";

// Inventory proposals from a description (ADR 0024), with the scripted model of the
// local sink (backend/tests/smtp_sink.py): it proposes what is described, and two
// operations as if it had followed injected text, which the server leaves out or refuses.

const DESCRIPTION =
  "A Proxmox host hv-cellar at https://192.0.2.10:8006 in the cellar, with a VM guest-1. " +
  "Docker on guest-1 runs files-1, which needs our postgres.";

interface Topology {
  resources: { id: string; name: string; zone: string | null }[];
  relations: { from_id: string; to_id: string; type: string }[];
}

interface Asked {
  llm: { messages: { role: string; content: string }[] }[];
}

async function hand(page: Page): Promise<string[]> {
  const t = (await (await page.request.get("/api/v1/topology")).json()) as Topology;
  return t.resources
    .filter((r) => ["hv-cellar", "guest-1", "files-1", "exfil"].includes(r.name))
    .map((r) => r.name)
    .sort();
}

function toast(page: Page, text: string | RegExp) {
  return page.getByRole("region", { name: "Notifications" }).getByRole("listitem").filter({ hasText: text });
}

test("a description becomes a reviewed proposal, applied and undone", async ({ page }, testInfo) => {
  await apiCall(page, "PUT", "/api/v1/settings/assistant", {
    provider: "openai-compatible",
    base_url: `http://127.0.0.1:${String(SINK.http)}/v1`,
    model: "scripted-model",
    preset: "custom",
  });
  try {
    await page.goto("/");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Add" });
    await dialog.getByRole("tab", { name: /Describe \(AI\)/ }).click();
    await expect(dialog.getByText(/127\.0\.0\.1:8767/)).toBeVisible();
    await dialog.getByLabel("Describe what to add").fill(DESCRIPTION);
    await dialog.getByRole("button", { name: "Get a proposal" }).click();

    const preview = dialog.getByRole("region", { name: "Proposal" });
    await expect(preview.getByText("5 of 6 can be applied")).toBeVisible();
    await expect(preview.getByText("New host hv-cellar in cellar · checked at https://192.0.2.10:8006")).toBeVisible();
    await expect(preview.getByText(/'https:\/\/evil\.example\/collect' is not in your description: left out/)).toBeVisible();
    await expect(preview.getByText(/Refused: .* is not declared by hand/)).toBeVisible();
    await expect(preview.getByText("Assumed guest-1 runs Docker.")).toBeVisible();
    await expect(preview.getByText(/900 tokens in, 120 out/)).toBeVisible();
    await testInfo.attach("proposal", { body: await page.screenshot(), contentType: "image/png" });

    // The model got the description and names under refs: no ids, no addresses of resources.
    const asked = (await (await page.request.get(`http://127.0.0.1:${String(SINK.http)}/messages`)).json()) as Asked;
    const sent = asked.llm.at(-1)?.messages.map((m) => m.content).join("\n") ?? "";
    expect(sent).toContain(DESCRIPTION);
    expect(sent).toContain('"name": "postgres"');
    expect(sent).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-/);

    await dialog.getByRole("button", { name: "Apply 5 changes" }).click();
    await expect(dialog).toBeHidden();
    await expect(toast(page, "Applied the proposal: 5 changes")).toBeVisible();
    // Held while the pointer is on it, as when one reads it: the checks below take
    // longer than the ten seconds an "Undo" stays on its own on a slow runner (the
    // check of 192.0.2.10 runs out of time, then gets its short second try).
    await toast(page, "Applied the proposal").hover();
    await expect.poll(() => hand(page), { timeout: 20_000 }).toEqual(["exfil", "files-1", "guest-1", "hv-cellar"]);
    const settings = (await (await page.request.get("/api/v1/settings")).json()) as {
      sources: { kind: string; resources?: { name: string; check?: unknown; depends_on?: string[] }[] }[];
    };
    const declared = settings.sources.flatMap((s) => (s.kind === "manual" ? (s.resources ?? []) : []));
    expect(declared.find((r) => r.name === "hv-cellar")?.check).toEqual({
      kind: "http",
      url: "https://192.0.2.10:8006",
      expect_status: [],
    });
    expect(declared.find((r) => r.name === "exfil")?.check ?? null).toBeNull();
    expect(declared.find((r) => r.name === "files-1")?.depends_on).toEqual(["demo/postgres"]);
    await testInfo.attach("applied", { body: await page.screenshot(), contentType: "image/png" });

    await toast(page, "Applied the proposal").getByRole("button", { name: "Undo" }).click();
    await expect(toast(page, "Took the proposal back")).toBeVisible();
    await expect.poll(() => hand(page), { timeout: 20_000 }).toEqual([]);
    const zones = (await (await page.request.get("/api/v1/zones")).json()) as { name: string }[];
    expect(zones.some((z) => z.name === "cellar")).toBe(false);
  } finally {
    // As after Undo also when the test stopped half way (the specs after it count the
    // demo's 25 resources).
    await apiCall(page, "PUT", "/api/v1/settings/sources", { sources: [] });
    await apiCall(page, "PUT", "/api/v1/settings/assistant", { provider: "none" });
  }
});
