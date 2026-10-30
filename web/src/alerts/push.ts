import { api } from "../api/client";

/** Push from the console to this browser (ADR 0034), also with the console closed. */
export function pushSupported(): boolean {
  return typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded = base64url.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (base64url.length % 4)) % 4);
  const raw = atob(padded);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

/** Subscribe this browser; false when the person or the browser said no. */
export async function subscribePush(): Promise<boolean> {
  if (!pushSupported()) return false;
  if ((await Notification.requestPermission()) !== "granted") return false;
  const registration = await navigator.serviceWorker.register("/sw.js");
  const { public_key: key } = await api.push();
  const subscription =
    (await registration.pushManager.getSubscription()) ??
    (await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) }));
  const json = subscription.toJSON();
  await api.subscribePush({ endpoint: json.endpoint ?? "", keys: { p256dh: json.keys?.p256dh ?? "", auth: json.keys?.auth ?? "" } });
  return true;
}

export async function unsubscribePush(): Promise<void> {
  if (!pushSupported()) return;
  const registration = await navigator.serviceWorker.getRegistration("/sw.js");
  const subscription = await registration?.pushManager.getSubscription();
  if (!subscription) return;
  await api.unsubscribePush(subscription.endpoint).catch(() => undefined);
  await subscription.unsubscribe();
}

const PUSH_FAILURE: Record<string, string> = {
  gone: "a browser had unsubscribed; turn notifications off and on there",
  unreachable: "the server could not reach the browser's push service (check its outbound access)",
  invalid_keys: "a browser sent unusable keys; turn notifications off and on there",
};

/** What a test notification to this account's browsers did, in fixed words. */
export function pushTestText(result: { sent: number; failed: readonly string[] }): string {
  if (result.sent === 0 && result.failed.length === 0) return "No browser of yours is subscribed. Turn notifications off and on.";
  const sent = result.sent === 1 ? "Sent to 1 browser." : `Sent to ${String(result.sent)} browsers.`;
  const reasons = [...new Set(result.failed)].map((code) => PUSH_FAILURE[code] ?? `the push service answered ${code}`);
  return reasons.length ? `${sent} Not delivered: ${reasons.join("; ")}.` : sent;
}

export { keyBytes };

