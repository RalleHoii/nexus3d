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
    await expect(page.getByRole("button", { name: "Assistant" })).toBeHidden();
    await expect(page.getByRole("complementary", { name: "Assistant" })).toBeHidden();
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Add" }).getByRole("tab", { name: /Describe/ })).toHaveCount(0);
    await testInfo.attach("ai off", { body: await page.screenshot(), contentType: "image/png" });
  } finally {
    await apiCall(page, "PUT", "/api/v1/settings/ai", { enabled: true });
    await apiCall(page, "PUT", "/api/v1/settings/assistant", { provider: "none" });
  }
});
