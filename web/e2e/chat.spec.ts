import { expect, test } from "@playwright/test";

import { apiCall, SINK } from "./helpers";

// The assistant on the right and switching AI off (ADR 0026), with the scripted model
// of the local sink (backend/tests/smtp_sink.py): it checks postgres once, then answers
// citing the evidence, with a little markup that must stay text.

test("the assistant answers with links and evidence; AI switched off hides it all", async ({ page }, testInfo) => {
  await apiCall(page, "PUT", "/api/v1/settings/assistant", {
    provider: "openai-compatible",
    base_url: `http://127.0.0.1:${String(SINK.http)}/v1`,
    model: "scripted-model",
    preset: "custom",
  });
  try {
    await page.goto("/");
    await page.getByRole("button", { name: "Assistant" }).click();
    const panel = page.getByRole("complementary", { name: "Assistant" });
    await expect(panel.getByText(/127\.0\.0\.1:8767/)).toBeVisible();
    await panel.getByRole("textbox", { name: "Question" }).fill("Is postgres fine?");
    await panel.getByRole("textbox", { name: "Question" }).press("Enter");

    const messages = panel.getByRole("list", { name: "Messages" });
    await expect(messages.getByText("Is postgres fine?")).toBeVisible();
    await expect(messages.getByRole("button", { name: "postgres", exact: true })).toBeVisible({ timeout: 20_000 });
    await expect(messages.getByText(/<b>Markup<\/b> stays text\./)).toBeVisible();
    await expect(messages.getByText(/1,690 tokens · 1 check/)).toBeVisible();
    await testInfo.attach("answer", { body: await page.screenshot(), contentType: "image/png" });

    await messages.getByRole("button", { name: "check_status · postgres" }).click();
    const evidence = page.getByRole("dialog", { name: "Evidence check_status" });
    await expect(evidence).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(evidence).toBeHidden();

    await messages.getByRole("button", { name: "postgres", exact: true }).click();
    await expect(page.getByRole("complementary", { name: "Resource details" }).getByRole("heading", { name: "postgres" })).toBeVisible();

    // A follow-up fills the input; nothing is asked by itself.
    await messages.getByRole("button", { name: "What depends on postgres?" }).click();
    await expect(panel.getByRole("textbox", { name: "Question" })).toHaveValue("What depends on postgres?");

    // Asked to create, it proposes; the person applies, and can take it back.
    await panel.getByRole("textbox", { name: "Question" }).fill(
      "Add a cellar zone with the host hv-cellar at https://192.0.2.10:8006, a VM guest-1 on it and files-1 on that",
    );
    await panel.getByRole("textbox", { name: "Question" }).press("Enter");
    const card = messages.getByRole("region", { name: "Proposed changes" });
    await expect(card).toBeVisible({ timeout: 20_000 });
    await expect(card.getByText(/hv-cellar/).first()).toBeVisible();
    // The injected address of the scripted proposal is left out, the foreign move refused.
    await expect(card.getByText(/evil\.example/)).toBeVisible();
    await expect(card.getByText(/^Refused:/).first()).toBeVisible();
    await testInfo.attach("proposal in the chat", { body: await page.screenshot(), contentType: "image/png" });
    await card.getByRole("button", { name: /^Apply \d+ changes$/ }).click();
    await expect(card.getByText("Applied.")).toBeVisible();
    await expect.poll(async () => {
      const t = (await (await page.request.get("/api/v1/topology")).json()) as { resources: { name: string }[] };
      return t.resources.some((r) => r.name === "hv-cellar");
    }, { timeout: 20_000 }).toBe(true);
    await card.getByRole("button", { name: "Undo" }).click();
    await expect(card.getByText("Taken back.")).toBeVisible();

    // The panel stays open across a reload, on the same conversation.
    await page.reload();
    await expect(page.getByRole("complementary", { name: "Assistant" }).getByRole("list", { name: "Messages" }).getByText("Is postgres fine?")).toBeVisible();

    // AI switched off: nothing of it is left in the console.
    await page.getByRole("button", { name: "Settings" }).click();
    await page.getByRole("tab", { name: "AI" }).click();
    const ai = page.getByRole("region", { name: "AI in this console" });
    await ai.getByLabel(/Hide everything AI/).check();
    await ai.getByRole("button", { name: "Save" }).click();
    await expect(ai.getByText("Saved")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Settings" })).toBeHidden();
    await expect(page.getByRole("button", { name: "Assistant", exact: true })).toBeHidden();
    await expect(page.getByRole("complementary", { name: "Assistant" })).toBeHidden();
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Add" }).getByRole("tab", { name: /Describe/ })).toHaveCount(0);
    await testInfo.attach("ai off", { body: await page.screenshot(), contentType: "image/png" });
  } finally {
    // Whatever was applied is gone also when the test stopped half way: the specs
    // after it count the demo's 25 resources.
    await apiCall(page, "PUT", "/api/v1/settings/sources", { sources: [] });
    await apiCall(page, "PUT", "/api/v1/settings/ai", { enabled: true });
    await apiCall(page, "PUT", "/api/v1/settings/assistant", { provider: "none" });
  }
});
