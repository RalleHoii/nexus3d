import { type ChildProcess, execFileSync, spawn } from "node:child_process";
import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

// A server with the real Go agent (ADR 0025): added in Settings → Servers, the agent
// started with the snippet's token against a fake Docker, the containers appear. The
// agent also reads this machine's neighbour table (ADR 0027): what it finds depends on
// the machine, so the test checks that discovery answers, and excludes a device when
// there is one.

function hasGo(): boolean {
  try {
    execFileSync("go", ["version"], { stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

async function until(check: () => boolean, ms: number): Promise<void> {
  const end = Date.now() + ms;
  while (!check()) {
    if (Date.now() > end) throw new Error("timed out");
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}

let dir = "";
let binary = "";

test.beforeAll(() => {
  if (!hasGo()) return;
  // Its own time: the first build may fetch the Go toolchain agent/go.mod names.
  test.setTimeout(240_000);
  dir = mkdtempSync(join(tmpdir(), "nexus3d-agent-"));
  binary = join(dir, "nexus3d-agent");
  execFileSync("go", ["build", "-o", binary, "./cmd/nexus3d-agent"], {
    cwd: "../agent",
    env: { ...process.env, CGO_ENABLED: "0" },
  });
});

test("a server joins with the agent and its containers appear", async ({ page }, testInfo) => {
  test.skip(!binary, "Go is not installed");
  const socket = join(dir, "docker.sock");
  const children: ChildProcess[] = [
    spawn("uv", ["run", "python", "-m", "tests.fake_docker", "--socket", socket], { cwd: "../backend", stdio: "ignore" }),
  ];
  try {
    await until(() => existsSync(socket), 30_000);

    await page.goto("/");
    await page.getByRole("button", { name: "Settings" }).click();
    await page.getByRole("tab", { name: "Servers" }).click();
    await page.getByLabel("Server name").fill("e2e-host");
    await page.getByLabel("Zone (optional)").fill("lab");
    await page.getByRole("button", { name: "Add server" }).click();
    const join_ = page.getByRole("region", { name: "Join e2e-host" });
    const snippet = (await join_.locator("pre").textContent()) ?? "";
    const token = /NEXUS3D_JOIN_TOKEN=(\S+)/.exec(snippet)?.[1] ?? "";
    const origin = /NEXUS3D_URL=(\S+)/.exec(snippet)?.[1] ?? "";
    expect(token.length).toBeGreaterThan(30);
    await expect(join_.getByRole("status")).toHaveText("Waiting for the agent…");
    await testInfo.attach("join", { body: await page.screenshot(), contentType: "image/png" });

    // The agent as the snippet starts it, through the console's own address.
    const started = Date.now();
    children.push(
      spawn(binary, [], {
        env: {
          PATH: process.env.PATH ?? "",
          NEXUS3D_URL: origin,
          NEXUS3D_JOIN_TOKEN: token,
          NEXUS3D_AGENT_INSECURE: "1",
          DOCKER_SOCKET: socket,
          NEXUS3D_AGENT_DATA: join(dir, "data"),
        },
        stdio: "ignore",
      }),
    );
    await expect(join_.getByRole("status")).toHaveText("Connected: 1 container found", { timeout: 30_000 });
    expect(Date.now() - started).toBeLessThan(30_000);
    await testInfo.attach("connected", { body: await page.screenshot(), contentType: "image/png" });

    const servers = page.getByRole("list", { name: "Servers" });
    await expect(servers.getByText(/found on its network\.|sees only its container network/)).toBeVisible({
      timeout: 30_000,
    });
    await join_.getByRole("button", { name: "Done" }).click();
    await expect(servers.getByText("connected")).toBeVisible();

    const topology = (await (await page.request.get("/api/v1/topology")).json()) as {
      resources: { name: string; external_id: string }[];
    };
    const found = topology.resources.find((r) => r.external_id.startsWith("device:"));
    if (found) {
      await page.keyboard.press("Escape");
      await page
        .getByRole("list", { name: "Resources" })
        .locator("[data-resource-id]")
        .filter({ has: page.getByText(found.name, { exact: true }) })
        .first()
        .click({ button: "right" });
      await page.getByRole("menu").getByRole("menuitem", { name: "Exclude from discovery" }).click();
      await expect(page.getByText(`Excluded ${found.name} from discovery.`, { exact: false })).toBeVisible();
      await page.getByRole("button", { name: "Settings" }).click();
      await page.getByRole("tab", { name: "Servers" }).click();
      await expect(servers.getByText("1 device excluded")).toBeVisible();
      await testInfo.attach("discovery", { body: await page.screenshot(), contentType: "image/png" });
    }
    await servers.getByRole("button", { name: "Remove" }).click();
    await page.getByRole("alertdialog", { name: "Remove e2e-host" }).getByRole("button", { name: "Remove" }).click();
    await expect(page.getByText("No servers yet.")).toBeVisible();
  } finally {
    for (const child of children) child.kill();
  }
});
