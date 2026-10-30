import { expect, it, vi } from "vitest";

import source from "../../public/sw.js?raw";

/** Run public/sw.js against a fake service worker scope. */
function load() {
  const handlers: Record<string, (event: unknown) => void> = {};
  const opened: string[] = [];
  const shown: { title: string; options: Record<string, unknown> }[] = [];
  const self = {
    location: { origin: "https://nexus.example" },
    addEventListener: (name: string, handler: (event: unknown) => void) => {
      handlers[name] = handler;
    },
    registration: {
      showNotification: (title: string, options: Record<string, unknown>) => {
        shown.push({ title, options });
        return Promise.resolve();
      },
    },
    clients: {
      matchAll: () => Promise.resolve([]),
      openWindow: (url: string) => {
        opened.push(url);
        return Promise.resolve();
      },
    },
  };
  // eslint-disable-next-line @typescript-eslint/no-implied-eval -- the worker's own file, for its test
  const run = new Function("self", source) as (scope: typeof self) => void;
  run(self);
  return { handlers, opened, shown };
}

async function click(url: unknown): Promise<string[]> {
  const { handlers, opened } = load();
  let done: Promise<unknown> = Promise.resolve();
  handlers.notificationclick?.({
    notification: { close: vi.fn(), data: { url } },
    waitUntil: (p: Promise<unknown>) => {
      done = p;
    },
  });
  await done;
  return opened;
}

it("opens only this console from a notification", async () => {
  expect(await click("/#/incident/01a172b1-3f56-70ca-b327-c993632a9d99")).toEqual([
    "https://nexus.example/#/incident/01a172b1-3f56-70ca-b327-c993632a9d99",
  ]);
  // Review: these pass a "starts with one slash" test but parse to another origin.
  for (const evil of ["/\\evil.example", "/\t/evil.example", "//evil.example", "https://evil.example/"]) {
    expect(await click(evil)).toEqual(["https://nexus.example/"]);
  }
});

it("shows what arrives as plain fields", async () => {
  const { handlers, shown } = load();
  let done: Promise<unknown> = Promise.resolve();
  handlers.push?.({
    data: { json: () => ({ title: "Nexus3d: postgres down", body: "down", url: "/x", tag: "t" }) },
    waitUntil: (p: Promise<unknown>) => {
      done = p;
    },
  });
  await done;
  expect(shown).toEqual([
    { title: "Nexus3d: postgres down", options: { body: "down", tag: "t", icon: "/favicon.svg", data: { url: "/x" } } },
  ]);
});
