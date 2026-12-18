import { expect, type Page, test } from "@playwright/test";

import { apiCall, SINK } from "./helpers";

// Alerts (ADR 0023): a simulated outage sends exactly one message per channel, and
// its end exactly one, through a local SMTP server and a Slack-compatible webhook.

interface Received {
  mails: { subject: string; body: string; recipients: string[] }[];
  webhooks: { text?: string; mrkdwn?: boolean }[];
}

async function received(page: Page): Promise<Received> {
  const response = await page.request.get(`http://127.0.0.1:${String(SINK.http)}/messages`);
  return (await response.json()) as Received;
}

test("a simulated outage sends one message and its end one", async ({ page }, testInfo) => {
  const before = await received(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("tab", { name: "Alerts" }).click();

  const channels = page.getByRole("region", { name: "Channels" });
  await channels.getByRole("button", { name: "New channel" }).click();
  let form = channels.getByRole("form", { name: "New channel" });
  await form.getByLabel("Name", { exact: true }).fill("ops-mail");
  await form.getByLabel("SMTP host").fill("127.0.0.1");
  await form.getByLabel("Port", { exact: true }).fill(String(SINK.smtp));
  await form.getByLabel("Encryption").selectOption("none");
  await form.getByLabel("From").fill("nexus3d@example.org");
  await form.getByLabel(/^To/).fill("ops@example.org");
  // This test is about one rule made by hand (the standard rules have their own tests).
  await form.getByLabel(/Send the standard alerts here/).uncheck();
  await form.getByRole("button", { name: "Add channel" }).click();
  await expect(channels.getByText("ops-mail")).toBeVisible();

  await channels.getByRole("button", { name: "New channel" }).click();
  form = channels.getByRole("form", { name: "New channel" });
  await form.getByLabel("Name", { exact: true }).fill("ops-chat");
  await form.getByLabel("Kind").selectOption("slack");
  await form.getByLabel(/Webhook URL/).fill(`http://127.0.0.1:${String(SINK.webhook)}/hooks/e2e`);
  await form.getByLabel(/Send the standard alerts here/).uncheck();
  await form.getByRole("button", { name: "Add channel" }).click();
  await expect(channels.getByText("ops-chat")).toBeVisible();

  const rules = page.getByRole("region", { name: "Rules" });
  await rules.getByRole("button", { name: "New rule" }).click();
  const rule = rules.getByRole("form", { name: "New rule" });
  await rule.getByLabel("Name", { exact: true }).fill("app-outages");
  await rule.getByLabel("For", { exact: true }).selectOption("zones");
  await rule.getByLabel("app-vps").check();
  await rule.getByLabel("ops-mail").check();
  await rule.getByLabel("ops-chat").check();
  await rule.getByLabel("Wait before the first message").selectOption("0");
  await rule.getByRole("button", { name: "Add rule" }).click();
  await expect(rules.getByText("app-outages")).toBeVisible();
  await testInfo.attach("alert-settings", { body: await page.screenshot(), contentType: "image/png" });
  await page.getByRole("button", { name: "Close settings" }).click();

  try {
    await apiCall(page, "PUT", "/api/v1/simulation/faults/cache-outage");
    await expect(page.getByRole("button", { name: "Alerts: 1 firing" })).toBeVisible({ timeout: 15_000 });
    await expect
      .poll(async () => {
        const now = await received(page);
        return [now.mails.length - before.mails.length, now.webhooks.length - before.webhooks.length];
      }, { timeout: 15_000 })
      .toEqual([1, 1]);
    await page.getByRole("button", { name: "Alerts: 1 firing" }).click();
    await expect(page.getByRole("dialog", { name: "Alerts" }).getByText("firing")).toBeVisible();
    await testInfo.attach("bell", { body: await page.screenshot(), contentType: "image/png" });
    await page.keyboard.press("Escape");

    await apiCall(page, "DELETE", "/api/v1/simulation/faults/cache-outage");
    await expect
      .poll(async () => {
        const now = await received(page);
        return [now.mails.length - before.mails.length, now.webhooks.length - before.webhooks.length];
      }, { timeout: 15_000 })
      .toEqual([2, 2]);
    // Nothing more comes while nothing changes.
    await page.waitForTimeout(3000);
    const after = await received(page);
    const mails = after.mails.slice(before.mails.length);
    const hooks = after.webhooks.slice(before.webhooks.length);
    expect(mails).toHaveLength(2);
    expect(hooks).toHaveLength(2);
    expect(mails[0]?.subject).toMatch(/^\[Nexus3d\] ALERT: /);
    expect(mails[1]?.subject).toMatch(/^\[Nexus3d\] RESOLVED: /);
    expect(mails[0]?.body).toContain("[simulated]");
    expect(mails[0]?.recipients).toEqual(["ops@example.org"]);
    expect(hooks[0]?.mrkdwn).toBe(false);
    expect(hooks[1]?.text).toMatch(/RESOLVED/);
    await expect(page.getByRole("button", { name: "Alerts", exact: true })).toBeVisible();
  } finally {
    // Leave no fault and no rule behind: the tests after it count what is hatched.
    await apiCall(page, "DELETE", "/api/v1/simulation/faults");
    const ids = (await (await page.request.get("/api/v1/alerts/rules")).json()) as { id: string }[];
    for (const { id } of ids) await apiCall(page, "DELETE", `/api/v1/alerts/rules/${id}`);
  }
});
