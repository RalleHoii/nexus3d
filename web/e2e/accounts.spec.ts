import { type Browser, expect, type Page, test } from "@playwright/test";

import { apiPost, totp } from "./helpers";

// Accounts, roles scoped to zones and second factors (ADR 0020, ADR 0021). New
// accounts only: the shared admin keeps signing in with its password alone.

const PASSWORD = "a long and unusual passphrase 42";

/** A one-time link created by the signed-in admin, outside the UI. */
async function invitation(page: Page, role: string): Promise<string> {
  await page.goto("/");
  const created = await apiPost<{ token: string }>(page, "/api/v1/invitations", { role, group_ids: [] });
  return created.token;
}

/** A fresh browser without the admin's session, at the admin page's origin or `origin`. */
async function stranger(browser: Browser, admin: Page, origin?: string): Promise<Page> {
  const baseURL = origin ?? new URL(admin.url()).origin;
  const context = await browser.newContext({ storageState: { cookies: [], origins: [] }, baseURL });
  return context.newPage();
}

async function join(page: Page, token: string, username: string): Promise<void> {
  await page.goto(`/?invite=${token}`);
  await expect(page.getByRole("heading", { name: "Join Nexus3d" })).toBeVisible();
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password (at least 12 characters)").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
}

async function signIn(page: Page, username: string): Promise<void> {
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("an administrator invites a viewer who sees only its zone", async ({ page, browser }, testInfo) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("tab", { name: "Users" }).click();
  const groups = page.getByRole("region", { name: "Groups" });
  await groups.getByRole("button", { name: "New group" }).click();
  await groups.getByLabel("Name").fill("edge-team");
  await groups.getByLabel("edge-vps").check();
  await groups.getByRole("button", { name: "Create group" }).click();
  await expect(groups.getByText("edge-team")).toBeVisible();

  const invite = page.getByRole("form", { name: "New invitation" });
  await invite.getByLabel("edge-team").check();
  await invite.getByLabel("For whom (optional)").fill("Eddie from the edge");
  await invite.getByRole("button", { name: "Create invitation link" }).click();
  const link = (await page.getByLabel("Invitation link").textContent()) ?? "";
  expect(link).toMatch(/\/\?invite=[\w-]{40,}$/);
  await testInfo.attach("users", { body: await page.screenshot(), contentType: "image/png" });

  const eddie = await stranger(browser, page);
  await eddie.goto(link);
  await expect(eddie.getByText("Viewer")).toBeVisible();
  await eddie.getByLabel("Username").fill("eddie");
  await eddie.getByLabel("Password (at least 12 characters)").fill(PASSWORD);
  await eddie.getByRole("button", { name: "Create account" }).click();

  await eddie.getByRole("group", { name: "View" }).getByRole("button", { name: "List" }).click();
  await expect(eddie.getByText("8 resources")).toBeVisible();
  const zones = await eddie.locator("[data-resource-id]").evaluateAll((rows) => rows.length);
  expect(zones).toBe(8);
  await expect(eddie.getByRole("button", { name: /^\+ Add$/ })).toHaveCount(0);
  await expect(eddie.getByRole("button", { name: "Settings" })).toHaveCount(0);
  expect(new URL(eddie.url()).search).toBe("");
  await testInfo.attach("viewer", { body: await eddie.screenshot(), contentType: "image/png" });

  // The link worked once.
  const again = await stranger(browser, page);
  await again.goto(link);
  await expect(again.getByRole("heading", { name: "Invitation not valid" })).toBeVisible();
});

test("a second factor from an authenticator app", async ({ page, browser }, testInfo) => {
  const token = await invitation(page, "operator");
  const otto = await stranger(browser, page);
  await join(otto, token, "otto");

  await otto.getByRole("button", { name: /otto/ }).click();
  const account = otto.getByRole("dialog", { name: "Account" });
  await account.getByRole("button", { name: "Set up…" }).click();
  await expect(account.getByRole("img", { name: "QR code for the authenticator app" })).toBeVisible();
  const secret = (await account.getByLabel("Setup key").textContent()) ?? "";
  await testInfo.attach("totp-setup", { body: await otto.screenshot(), contentType: "image/png" });
  await account.getByLabel("Code from the app").fill(totp(secret));
  await account.getByRole("button", { name: "Turn on" }).click();
  const codes = account.getByRole("list", { name: "Recovery codes" }).getByRole("listitem");
  await expect(codes).toHaveCount(10);
  const recovery = (await codes.first().textContent()) ?? "";
  await testInfo.attach("recovery-codes", { body: await otto.screenshot(), contentType: "image/png" });
  await account.getByRole("button", { name: "I have saved them" }).click();
  await expect(account.getByRole("region", { name: "Authenticator app" }).getByText("on")).toBeVisible();
  await account.getByRole("button", { name: "Close account" }).click();

  await otto.getByRole("button", { name: "Sign out" }).click();
  await signIn(otto, "otto");
  await expect(otto.getByRole("heading", { name: "Second step" })).toBeVisible();
  expect((await otto.request.get("/api/v1/topology")).status()).toBe(401);
  await testInfo.attach("second-step", { body: await otto.screenshot(), contentType: "image/png" });
  // The code that turned it on counts once: the next one signs in.
  await otto.getByLabel("Code from the authenticator app").fill(totp(secret, Math.floor(Date.now() / 30_000) + 1));
  await otto.getByRole("button", { name: "Confirm" }).click();
  await expect(otto.getByRole("button", { name: /otto/ })).toBeVisible();

  await otto.getByRole("button", { name: "Sign out" }).click();
  await signIn(otto, "otto");
  await otto.getByRole("button", { name: "Use a recovery code" }).click();
  await otto.getByLabel("Recovery code").fill(recovery);
  await otto.getByRole("button", { name: "Confirm" }).click();
  await expect(otto.getByRole("button", { name: /otto/ })).toBeVisible();
});

test("a passkey from a virtual authenticator", async ({ page, browser }, testInfo) => {
  const token = await invitation(page, "viewer");
  // Passkeys need a host name: an IP address cannot be a relying party.
  const local = new URL(page.url());
  local.hostname = "localhost";
  const vera = await stranger(browser, page, local.origin);
  const cdp = await vera.context().newCDPSession(vera);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  await join(vera, token, "vera");

  await vera.getByRole("button", { name: /vera/ }).click();
  const account = vera.getByRole("dialog", { name: "Account" });
  await account.getByLabel("Name of the device").fill("Virtual key");
  await account.getByRole("button", { name: "Add a passkey" }).click();
  await expect(account.getByRole("list", { name: "Passkeys" }).getByText("Virtual key")).toBeVisible();
  await testInfo.attach("passkeys", { body: await vera.screenshot(), contentType: "image/png" });
  await account.getByRole("button", { name: "Close account" }).click();

  await vera.getByRole("button", { name: "Sign out" }).click();
  await signIn(vera, "vera");
  await expect(vera.getByRole("heading", { name: "Second step" })).toBeVisible();
  await vera.getByRole("button", { name: "Use a passkey" }).click();
  await expect(vera.getByRole("button", { name: /vera/ })).toBeVisible();
});
