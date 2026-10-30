import { type AlertRuleInput, api } from "../api/client";

/** What most installations want sent, on everything: an outage, a source that cannot be
 * read, a certificate that expires. Made from the console's own rules, editable after. */
export const STANDARD_RULES: readonly Omit<AlertRuleInput, "channel_ids">[] = [
  // Two minutes against flapping, as for a rule made by hand.
  { name: "outages", trigger: "incident", scope: { kind: "all", values: [] }, enabled: true, delay_seconds: 120, repeat_minutes: 0, notify_resolved: true },
  // A source can miss one read; five minutes before it counts.
  { name: "sources", trigger: "source", scope: { kind: "all", values: [] }, enabled: true, delay_seconds: 300, repeat_minutes: 0, notify_resolved: true },
  { name: "certificates", trigger: "certificate", scope: { kind: "all", values: [] }, enabled: true, delay_seconds: 0, repeat_minutes: 0, notify_resolved: true },
];

/** The standard rules send to `channelIds` too: missing ones are made, existing ones
 * (by name) get the channels added; other rules are left alone. */
export async function sendStandardAlerts(channelIds: readonly string[]): Promise<void> {
  const rules = await api.alertRules();
  for (const standard of STANDARD_RULES) {
    const found = rules.find((r) => r.name === standard.name);
    if (!found) {
      await api.addAlertRule({ ...standard, channel_ids: [...channelIds] });
      continue;
    }
    const known = found.channel_ids ?? [];
    const added = channelIds.filter((c) => !known.includes(c));
    if (added.length === 0) continue;
    await api.updateAlertRule(found.id, {
      name: found.name,
      enabled: found.enabled,
      trigger: found.trigger,
      scope: found.scope,
      delay_seconds: found.delay_seconds,
      repeat_minutes: found.repeat_minutes,
      notify_resolved: found.notify_resolved,
      channel_ids: [...known, ...added],
    });
  }
}
