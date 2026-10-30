import { afterEach, expect, it, vi } from "vitest";

import { keyBytes, pushSupported, pushTestText, subscribePush, unsubscribePush } from "./push";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("turns the console's key into the bytes the browser wants", () => {
  expect(Array.from(keyBytes("BAEC"))).toEqual([4, 1, 2]);
  expect(Array.from(keyBytes("-_8"))).toEqual([251, 255]);
});

it("subscribes this browser with the console's key and sends the subscription", async () => {
  const posted: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/v1/push") return Promise.resolve(Response.json({ public_key: "BAEC", subscriptions: 0 }));
      if (url === "/api/v1/push/subscriptions") {
        posted.push(JSON.parse(init?.body as string));
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return Promise.resolve(new Response(null, { status: 404 }));
    }),
  );
  const subscribe = vi.fn((options: { applicationServerKey: Uint8Array }) =>
    Promise.resolve({
      endpoint: "https://fcm.googleapis.com/fcm/send/x",
      toJSON: () => ({ endpoint: "https://fcm.googleapis.com/fcm/send/x", keys: { p256dh: "k", auth: "a" } }),
      options,
    }),
  );
  const register = vi.fn(() => Promise.resolve({ pushManager: { getSubscription: () => Promise.resolve(null), subscribe } }));
  vi.stubGlobal("Notification", Object.assign(vi.fn(), { requestPermission: () => Promise.resolve("granted") }));
  vi.stubGlobal("PushManager", vi.fn());
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { register } });
  expect(pushSupported()).toBe(true);
  expect(await subscribePush()).toBe(true);
  expect(register).toHaveBeenCalledWith("/sw.js");
  expect(Array.from(subscribe.mock.calls[0]?.[0].applicationServerKey ?? [])).toEqual([4, 1, 2]);
  expect(posted).toEqual([{ endpoint: "https://fcm.googleapis.com/fcm/send/x", keys: { p256dh: "k", auth: "a" } }]);
});

it("does nothing without the person's permission", async () => {
  vi.stubGlobal("Notification", Object.assign(vi.fn(), { requestPermission: () => Promise.resolve("denied") }));
  vi.stubGlobal("PushManager", vi.fn());
  const register = vi.fn();
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { register } });
  expect(await subscribePush()).toBe(false);
  expect(register).not.toHaveBeenCalled();
});

it("unsubscribes this browser and tells the console", async () => {
  const fetches: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      fetches.push(url);
      return Promise.resolve(new Response(null, { status: 204 }));
    }),
  );
  const unsubscribe = vi.fn(() => Promise.resolve(true));
  const getRegistration = vi.fn(() =>
    Promise.resolve({ pushManager: { getSubscription: () => Promise.resolve({ endpoint: "https://fcm.googleapis.com/fcm/send/x", unsubscribe }) } }),
  );
  vi.stubGlobal("Notification", vi.fn());
  vi.stubGlobal("PushManager", vi.fn());
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { getRegistration } });
  await unsubscribePush();
  expect(fetches).toEqual(["/api/v1/push/unsubscribe"]);
  expect(unsubscribe).toHaveBeenCalled();
});

it("says what a test notification did, in fixed words", () => {
  expect(pushTestText({ sent: 0, failed: [] })).toMatch(/No browser of yours/);
  expect(pushTestText({ sent: 1, failed: [] })).toBe("Sent to 1 browser.");
  expect(pushTestText({ sent: 2, failed: ["gone", "gone", "unreachable"] })).toBe(
    "Sent to 2 browsers. Not delivered: a browser had unsubscribed; turn notifications off and on there; the server could not reach the browser's push service (check its outbound access).",
  );
  expect(pushTestText({ sent: 0, failed: ["http_403"] })).toBe("Sent to 0 browsers. Not delivered: the push service answered http_403.");
});
