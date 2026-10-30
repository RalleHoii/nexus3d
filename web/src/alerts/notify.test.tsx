import { renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Incident } from "../api/client";
import { newIncidents, useIncidentNotifications } from "./notify";

const incident = (id: string, title: string): Incident => ({
  id, title, state: "open", severity: "down", simulated: false, opened_at: "", updated_at: "",
  resolved_at: null, suspected_origin_id: null, member_count: 1,
});

afterEach(() => {
  vi.unstubAllGlobals();
});

it("finds incidents not seen before, none on the first load", () => {
  expect(newIncidents(null, [incident("a", "x")])).toEqual([]);
  expect(newIncidents(new Set(["a"]), [incident("a", "x"), incident("b", "y")]).map((i) => i.id)).toEqual(["b"]);
});

it("notifies of a new incident while the tab is in the background", () => {
  const shown: { title: string; options: NotificationOptions }[] = [];
  class FakeNotification {
    static permission = "granted";
    onclick: (() => void) | null = null;
    constructor(title: string, options: NotificationOptions) {
      shown.push({ title, options });
    }
    close() {}
  }
  vi.stubGlobal("Notification", FakeNotification);
  Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
  const { rerender } = renderHook(({ list }) => { useIncidentNotifications(list, true); }, {
    initialProps: { list: [incident("a", "postgres down")] },
  });
  expect(shown).toEqual([]); // what was open before is not news
  rerender({ list: [incident("a", "postgres down"), incident("b", "redis <b>down</b>")] });
  expect(shown).toEqual([{ title: "Nexus3d: redis <b>down</b>", options: { body: "down", tag: "b" } }]);
  rerender({ list: [incident("b", "redis <b>down</b>")] });
  expect(shown).toHaveLength(1);
});

it("stays quiet while switched off", () => {
  const shown: string[] = [];
  const notify = vi.fn((title: string) => {
    shown.push(title);
  });
  vi.stubGlobal("Notification", Object.assign(notify, { permission: "granted" }));
  const { rerender } = renderHook(({ list }) => { useIncidentNotifications(list, false); }, {
    initialProps: { list: [] as Incident[] },
  });
  rerender({ list: [incident("b", "redis down")] });
  expect(shown).toEqual([]);
});

it("hands this browser's push subscription in again after a new sign-in", async () => {
  vi.resetModules();
  const subscribe = vi.fn(() => Promise.resolve(true));
  vi.doMock("./push", () => ({ pushSupported: () => true, subscribePush: subscribe, unsubscribePush: vi.fn() }));
  vi.stubGlobal("Notification", { permission: "granted", requestPermission: vi.fn() });
  window.localStorage.setItem("nexus3d.notify", "push");
  const { useNotifySetting } = await import("./notify");
  const { result } = renderHook(() => useNotifySetting());
  expect(result.current.push).toBe(true);
  expect(subscribe).toHaveBeenCalledTimes(1);
  window.localStorage.removeItem("nexus3d.notify");
  vi.doUnmock("./push");
});
