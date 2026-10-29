import { expect, test } from "@playwright/test";

// The service worker for push notifications (ADR 0034) is served and allowed by the
// console's content security policy.
test("the service worker registers", async ({ page }) => {
  await page.goto("/");
  const scope = await page.evaluate(async () => {
    const registration = await navigator.serviceWorker.register("/sw.js");
    return registration.scope;
  });
  expect(new URL(scope).pathname).toBe("/");
  const response = await page.request.get("/sw.js");
  expect(response.headers()["content-type"]).toContain("javascript");
});
