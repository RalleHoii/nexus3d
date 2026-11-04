import { readFile } from "node:fs/promises";

import { expect, test } from "@playwright/test";

import { apiCall } from "./helpers";

type Topology = {
  resources: { id: string; name: string; status: string }[];
  relations: { from_id: string; to_id: string; origin: string }[];
};

test("a device added by hand is checked, linked and survives export and import", async ({
  page,
}) => {
  try {
    await page.goto("/");
    await page.getByRole("button", { name: "Settings" }).click();
    const dialog = page.getByRole("dialog", { name: "Settings" });
    await dialog.getByRole("tab", { name: "By hand" }).click();

    await dialog.getByRole("button", { name: "+ Add resource" }).click();
    const editor = dialog.getByRole("form", { name: "Resource" });
    await editor.getByLabel("Name").fill("gateway");
    // The e2e backend's own port: open, so the check is healthy.
    await editor.getByLabel("Address").fill("127.0.0.1:8765");
    await editor
      .getByRole("button", { name: /dependencies and attributes/i })
      .click();
    await editor.getByLabel("Add dependency").fill("demo/postgres");
    await editor
      .getByLabel("Add dependency")
      .locator("..")
      .getByRole("button", { name: "Add" })
      .click();
    await editor.getByRole("button", { name: "Done" }).click();
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(dialog.getByText("Saved")).toBeVisible();

    await expect
      .poll(
        async () => {
          const t = (await (
            await page.request.get("/api/v1/topology")
          ).json()) as Topology;
          const gateway = t.resources.find((r) => r.name === "gateway");
          const postgres = t.resources.find((r) => r.name === "postgres");
          const linked = t.relations.some(
            (e) =>
              e.from_id === gateway?.id &&
              e.to_id === postgres?.id &&
              e.origin === "declared",
          );
          return `${gateway?.status ?? "missing"} ${String(linked)}`;
        },
        { timeout: 20_000 },
      )
      .toBe("healthy true");

    await dialog.getByRole("tab", { name: "Backup" }).click();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      dialog.getByRole("button", { name: "Download configuration" }).click(),
    ]);
    const exported = await readFile(await download.path(), "utf-8");
    expect(exported).toContain("name: gateway");
    // A failure is down after two rounds by default (left out of the export); the
    // import sets one, so the changed port shows as down within a round.
    expect(exported).toContain("- kind: manual\n");
    expect(exported).not.toContain("confirm_after");

    await dialog
      .getByLabel("Configuration", { exact: true })
      .fill(exported.replace("port: 8765", "port: 9").replace("- kind: manual\n", "- kind: manual\n  confirm_after: 1\n"));
    await dialog.getByRole("button", { name: "Preview" }).click();
    await expect(
      dialog.getByLabel("Import preview").getByText("inventory"),
    ).toBeVisible();
    await dialog
      .getByLabel("Import", { exact: true })
      .getByRole("button", { name: "Save" })
      .click();
    await expect
      .poll(
        async () => {
          const t = (await (
            await page.request.get("/api/v1/topology")
          ).json()) as Topology;
          return t.resources.find((r) => r.name === "gateway")?.status;
        },
        { timeout: 20_000 },
      )
      .toBe("down");
  } finally {
    await apiCall(page, "PUT", "/api/v1/settings/sources", { sources: [] });
  }
});
