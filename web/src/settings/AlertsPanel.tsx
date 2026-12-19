import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { cloneElement, type ReactElement, useId, useState } from "react";

import {
  type AlertChannel,
  type AlertChannelInput,
  type AlertRule,
  type AlertRuleInput,
  type AlertScope,
  api,
} from "../api/client";
import { useTopology, useZones } from "../api/queries";
import { reload } from "../api/refresh";
import { localTime } from "../ui/time";
import { deliveryHint } from "./deliveryHint";
import { Panel } from "./kit";
import { sendStandardAlerts } from "./standardRules";
import { errorText, inputClass, NAME_HINT, NAME_PATTERN, nameInput } from "./save";

type Kind = AlertChannel["kind"];
type Trigger = AlertRule["trigger"];
type ScopeKind = AlertScope["kind"];

const KIND_LABEL: Record<Kind, string> = {
  email: "E-mail (SMTP)",
  discord: "Discord",
  slack: "Slack (or Mattermost)",
  telegram: "Telegram",
  ntfy: "ntfy",
  gotify: "Gotify",
};
const SECRET_LABEL: Record<Kind, string> = {
  email: "Password (optional)",
  discord: "Webhook URL",
  slack: "Webhook URL",
  telegram: "Bot token",
  ntfy: "Access token (optional)",
  gotify: "App token",
};
const SECRET_HINT: Record<Kind, string> = {
  email: "Only with TLS. Stored encrypted; never shown again.",
  discord: "Server settings → Integrations → Webhooks → Copy Webhook URL. Stored encrypted; never shown again.",
  slack: "An incoming webhook (https://hooks.slack.com/services/…). Stored encrypted; never shown again.",
  telegram: "From @BotFather (/newbot, or /mybots → API Token). Stored encrypted; never shown again.",
  ntfy: "Only for a topic with access control (tk_…). Stored encrypted; never shown again.",
  gotify: "Apps → Create application → its token. Stored encrypted; never shown again.",
};
const URL_HINT: Partial<Record<Kind, string>> = {
  ntfy: "https://ntfy.sh/your-topic: on ntfy.sh anyone who knows the topic reads it, so make it long and random. Your own server: list its host in NEXUS3D_ALERT_WEBHOOK_HOSTS.",
  gotify: "Your Gotify server, e.g. https://gotify.example; list its host in NEXUS3D_ALERT_WEBHOOK_HOSTS.",
};
const TRIGGER_LABEL: Record<Trigger, string> = {
  incident: "An incident (one message per outage)",
  source: "A source cannot be read",
  certificate: "A certificate expires soon or has expired",
};

const small =
  "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";
const primary = "rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60";
const select = "mt-1 w-full rounded-md border border-line-control bg-bg px-2 py-2 text-sm";

function useChange<T>(action: (value: T) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: action,
    onSettled: () => {
      reload(client, ["alert-channels", "alert-rules", "alerts", "audit"]);
    },
  });
}

function Problem({ error }: { error: unknown }) {
  return error ? (
    <p role="alert" className="text-sm text-down">
      {errorText(error)}
    </p>
  ) : null;
}

/** A labelled control; the label names it by id, so a select is not named by its options. */
function Field({ label, children, hint }: { label: string; children: ReactElement<{ id?: string }>; hint?: string }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mono-label block text-faint">
        {label}
      </label>
      {cloneElement(children, { id })}
      {hint ? <span className="mt-1 block text-xs text-faint">{hint}</span> : null}
    </div>
  );
}

// --- channels ---

interface ChannelDraft {
  name: string;
  kind: Kind;
  enabled: boolean;
  host: string;
  port: string;
  tls: "starttls" | "tls" | "none";
  sender: string;
  recipients: string;
  username: string;
  chatId: string;
  /** ntfy topic or Gotify server. */
  url: string;
  secret: string;
  /** Remove the stored SMTP password. */
  clear: boolean;
}

function draftOf(channel: AlertChannel | null): ChannelDraft {
  const s = (channel?.settings ?? {}) as Record<string, unknown>;
  const text = (key: string, fallback = "") => {
    const value = s[key];
    return typeof value === "string" ? value : fallback;
  };
  return {
    name: channel?.name ?? "",
    kind: channel?.kind ?? "email",
    enabled: channel?.enabled ?? true,
    host: text("host"),
    port: typeof s.port === "number" ? String(s.port) : "587",
    tls: (text("tls", "starttls") as ChannelDraft["tls"]),
    sender: text("sender"),
    recipients: Array.isArray(s.recipients) ? (s.recipients as string[]).join(", ") : "",
    username: text("username"),
    chatId: text("chat_id"),
    url: text("url"),
    secret: "",
    clear: false,
  };
}

function inputOf(draft: ChannelDraft): AlertChannelInput {
  const settings: Record<string, unknown> =
    draft.kind === "email"
      ? {
          host: draft.host.trim(),
          port: Number(draft.port),
          tls: draft.tls,
          sender: draft.sender.trim(),
          recipients: draft.recipients.split(/[,\s]+/).filter(Boolean),
          ...(draft.username.trim() ? { username: draft.username.trim() } : {}),
        }
      : draft.kind === "telegram"
        ? { chat_id: draft.chatId.trim() }
        : draft.kind === "ntfy" || draft.kind === "gotify"
          ? { url: draft.url.trim() }
          : {};
  // On a change, an empty secret field keeps the stored one.
  const secret = draft.secret.trim() ? { secret: draft.secret.trim() } : draft.clear ? { secret: "" } : {};
  return { name: draft.name.trim(), kind: draft.kind, enabled: draft.enabled, settings, ...secret };
}

function ChannelForm({ channel, onDone }: { channel: AlertChannel | null; onDone: () => void }) {
  const [draft, setDraft] = useState<ChannelDraft>(() => draftOf(channel));
  const set = <K extends keyof ChannelDraft>(key: K, value: ChannelDraft[K]) => {
    setDraft((d) => ({ ...d, [key]: value }));
  };
  // A new channel gets the standard alerts unless unticked: without a rule nothing is sent.
  const [standard, setStandard] = useState(true);
  const save = useChange(async (input: AlertChannelInput) => {
    if (channel) return api.updateAlertChannel(channel.id, input);
    const added = await api.addAlertChannel(input);
    if (standard) await sendStandardAlerts([added.id]);
    return added;
  });
  return (
    <form
      aria-label={channel ? `Edit channel ${channel.name}` : "New channel"}
      className="space-y-3 rounded-md border border-line bg-bg p-3"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate(inputOf(draft), { onSuccess: onDone });
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name">
          <input required pattern={NAME_PATTERN} title={NAME_HINT} placeholder="e.g. my-phone" value={draft.name} onChange={(e) => { set("name", nameInput(e.target.value)); }} className={`mt-1 ${inputClass}`} />
        </Field>
        <Field label="Kind">
          <select disabled={channel !== null} value={draft.kind} onChange={(e) => { set("kind", e.target.value as Kind); }} className={select}>
            {(Object.keys(KIND_LABEL) as Kind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k]}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {draft.kind === "email" ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Field label="SMTP host">
              <input required value={draft.host} placeholder="mail.example.org" onChange={(e) => { set("host", e.target.value); }} className={`mt-1 ${inputClass}`} />
            </Field>
          </div>
          <Field label="Port">
            <input required inputMode="numeric" value={draft.port} onChange={(e) => { set("port", e.target.value); }} className={`mt-1 ${inputClass}`} />
          </Field>
          <Field label="Encryption">
            <select value={draft.tls} onChange={(e) => { set("tls", e.target.value as ChannelDraft["tls"]); }} className={select}>
              <option value="starttls">STARTTLS (port 587)</option>
              <option value="tls">TLS (port 465)</option>
              <option value="none">None (local relay, no password)</option>
            </select>
          </Field>
          <Field label="From">
            <input required type="email" value={draft.sender} onChange={(e) => { set("sender", e.target.value); }} className={`mt-1 ${inputClass}`} />
          </Field>
          <Field label="User (optional)">
            <input value={draft.username} autoComplete="off" onChange={(e) => { set("username", e.target.value); }} className={`mt-1 ${inputClass}`} />
          </Field>
          <div className="sm:col-span-3">
            <Field label="To (up to 10, separated by commas)">
              <input required value={draft.recipients} onChange={(e) => { set("recipients", e.target.value); }} className={`mt-1 ${inputClass}`} />
            </Field>
          </div>
        </div>
      ) : null}
      {draft.kind === "telegram" ? (
        <Field
          label="Chat id"
          hint="Your own numeric id (send the bot /start first), a group's id (starts with -, supergroups with -100; add the bot to it) or @channelname (the bot must be an administrator)."
        >
          <input required value={draft.chatId} onChange={(e) => { set("chatId", e.target.value); }} className={`mt-1 ${inputClass}`} />
        </Field>
      ) : null}
      {URL_HINT[draft.kind] ? (
        <Field label={draft.kind === "ntfy" ? "Topic address" : "Server address"} hint={URL_HINT[draft.kind]}>
          <input required type="url" value={draft.url} placeholder={draft.kind === "ntfy" ? "https://ntfy.sh/…" : "https://gotify.example"} onChange={(e) => { set("url", e.target.value); }} className={`mt-1 ${inputClass}`} />
        </Field>
      ) : null}
      <Field
        label={SECRET_LABEL[draft.kind]}
        hint={
          channel?.secret_set
            ? draft.kind === "email"
              ? "Set. Leave empty to keep it; a new server, port, encryption or user needs it again."
              : draft.kind === "ntfy" || draft.kind === "gotify"
                ? "Set. Leave empty to keep it; a new address needs it again."
                : "Set. Leave empty to keep it."
            : SECRET_HINT[draft.kind]
        }
      >
        <input
          type="password"
          autoComplete="off"
          required={!channel && draft.kind !== "email" && draft.kind !== "ntfy"}
          value={draft.secret}
          onChange={(e) => { set("secret", e.target.value); }}
          className={`mt-1 ${inputClass}`}
        />
      </Field>
      {channel?.secret_set && (draft.kind === "email" || draft.kind === "ntfy") && !draft.secret ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={draft.clear} onChange={(e) => { set("clear", e.target.checked); }} className="accent-[var(--ember)]" />
          Remove the stored {draft.kind === "email" ? "password" : "token"}
        </label>
      ) : null}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={draft.enabled} onChange={(e) => { set("enabled", e.target.checked); }} className="accent-[var(--ember)]" />
        Enabled
      </label>
      {channel ? null : (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={standard} onChange={(e) => { setStandard(e.target.checked); }} className="mt-1 accent-[var(--ember)]" />
          <span>
            Send the standard alerts here
            <span className="block text-xs text-faint">
              Every outage, a source that cannot be read and an expiring certificate (rules outages, sources and certificates; change them below).
            </span>
          </span>
        </label>
      )}
      <Problem error={save.error} />
      <div className="flex gap-2">
        <button type="submit" disabled={save.isPending} className={primary}>
          {channel ? "Save channel" : "Add channel"}
        </button>
        <button type="button" className={small} onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function ChannelItem({ channel, onEdit }: { channel: AlertChannel; onEdit: () => void }) {
  const [result, setResult] = useState<string | null>(null);
  const test = useMutation({
    mutationFn: () => api.testAlertChannel(channel.id),
    onSuccess: (r) => {
      if (r.sent) {
        setResult("Test message sent.");
        return;
      }
      const code = r.error ?? "error";
      const hint = deliveryHint(channel.kind, code);
      setResult(`Not sent (${code}).${hint ? ` ${hint}` : ""}`);
    },
  });
  const lastHint =
    channel.last_state !== "sent" && channel.last_error && !result ? deliveryHint(channel.kind, channel.last_error) : null;
  const remove = useChange(() => api.deleteAlertChannel(channel.id));
  const [confirm, setConfirm] = useState(false);
  return (
    <li className="space-y-1 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1">
          <span className="text-fg">{channel.name}</span>
          {!channel.enabled ? <span className="mono-label ml-2 text-faint">off</span> : null}
          <span className="block text-xs text-faint">
            {KIND_LABEL[channel.kind]}
            {channel.last_state
              ? ` · last ${channel.last_state}${channel.last_error ? ` (${channel.last_error})` : ""}${channel.last_at ? ` ${localTime(channel.last_at)}` : ""}`
              : " · nothing sent yet"}
          </span>
        </span>
        <button type="button" className={small} disabled={test.isPending} onClick={() => { setResult(null); test.mutate(); }}>
          {test.isPending ? "Sending…" : "Send test"}
        </button>
        <button type="button" className={small} onClick={onEdit}>
          Edit
        </button>
        {confirm ? (
          <button type="button" className={`${small} text-down`} onClick={() => { remove.mutate(undefined); }}>
            Really delete?
          </button>
        ) : (
          <button type="button" className={small} onClick={() => { setConfirm(true); }}>
            Delete
          </button>
        )}
      </div>
      {result ? <p role="status" className={`text-xs ${result.startsWith("Test") ? "text-healthy" : "text-down"}`}>{result}</p> : null}
      {lastHint ? <p className="text-xs text-muted">{lastHint}</p> : null}
      <Problem error={test.error ?? remove.error} />
    </li>
  );
}

function Channels({ channels }: { channels: readonly AlertChannel[] }) {
  const [editing, setEditing] = useState<string | null>(null);
  return (
    <section aria-label="Channels" className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h3 className="text-sm font-medium text-fg">Channels</h3>
        {editing === null ? (
          <button type="button" className={small} onClick={() => { setEditing(""); }}>
            New channel
          </button>
        ) : null}
      </div>
      <p className="text-sm text-muted">Where messages go. Messages name statuses, resources and zones, never logs.</p>
      {editing === "" ? <ChannelForm channel={null} onDone={() => { setEditing(null); }} /> : null}
      <ul className="divide-y divide-line rounded-md border border-line">
        {channels.length === 0 ? <li className="p-3 text-sm text-faint">No channels yet.</li> : null}
        {channels.map((c) =>
          editing === c.id ? (
            <li key={c.id} className="p-2">
              <ChannelForm channel={c} onDone={() => { setEditing(null); }} />
            </li>
          ) : (
            <ChannelItem key={c.id} channel={c} onEdit={() => { setEditing(c.id); }} />
          ),
        )}
      </ul>
    </section>
  );
}

// --- rules ---

function emptyRule(): AlertRuleInput {
  return {
    name: "",
    enabled: true,
    trigger: "incident",
    scope: { kind: "all", values: [] },
    channel_ids: [],
    delay_seconds: 120,
    repeat_minutes: 0,
    notify_resolved: true,
  };
}

function Picker({ label, options, chosen, onChange }: {
  label: string;
  options: { value: string; label: string }[];
  chosen: readonly string[];
  onChange: (values: string[]) => void;
}) {
  if (options.length === 0) return <p className="text-sm text-faint">Nothing to choose from yet.</p>;
  return (
    <fieldset aria-label={label} className="flex max-h-40 flex-wrap gap-2 overflow-y-auto">
      {options.map((o) => (
        <label key={o.value} className="flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-sm has-checked:border-ember">
          <input
            type="checkbox"
            checked={chosen.includes(o.value)}
            onChange={(e) => {
              onChange(e.target.checked ? [...chosen, o.value] : chosen.filter((v) => v !== o.value));
            }}
            className="accent-[var(--ember)]"
          />
          {o.label}
        </label>
      ))}
    </fieldset>
  );
}

function RuleForm({ rule, channels, onDone }: { rule: AlertRule | null; channels: readonly AlertChannel[]; onDone: () => void }) {
  const [draft, setDraft] = useState<AlertRuleInput>(() => (rule ? { ...rule } : emptyRule()));
  const zones = (useZones().data ?? []).map((z) => ({ value: z.name, label: z.name }));
  const resources = (useTopology().data?.resources ?? [])
    .map((r) => ({ value: r.id, label: r.name }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const [tags, setTags] = useState(() =>
    rule?.scope?.kind === "tags" ? (rule.scope.values ?? []).join(", ") : "",
  );
  const save = useChange((input: AlertRuleInput) => (rule ? api.updateAlertRule(rule.id, input) : api.addAlertRule(input)));
  const scope: AlertScope = draft.scope ?? { kind: "all", values: [] };
  const setScope = (kind: ScopeKind, values: string[] = []) => {
    setDraft((d) => ({ ...d, scope: { kind, values } }));
  };
  return (
    <form
      aria-label={rule ? `Edit rule ${rule.name}` : "New rule"}
      className="space-y-3 rounded-md border border-line bg-bg p-3"
      onSubmit={(event) => {
        event.preventDefault();
        const values =
          scope.kind === "tags" ? tags.split(/[,\s]+/).filter(Boolean) : scope.kind === "all" ? [] : (scope.values ?? []);
        save.mutate({ ...draft, name: draft.name.trim(), scope: { kind: scope.kind, values } }, { onSuccess: onDone });
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name">
          <input required pattern={NAME_PATTERN} title={NAME_HINT} placeholder="e.g. outages" value={draft.name} onChange={(e) => { setDraft({ ...draft, name: nameInput(e.target.value) }); }} className={`mt-1 ${inputClass}`} />
        </Field>
        <Field label="When">
          <select
            value={draft.trigger}
            onChange={(e) => {
              const trigger = e.target.value as Trigger;
              setDraft({ ...draft, trigger, scope: trigger === "source" ? { kind: "all", values: [] } : scope });
            }}
            className={select}
          >
            {(Object.keys(TRIGGER_LABEL) as Trigger[]).map((t) => (
              <option key={t} value={t}>
                {TRIGGER_LABEL[t]}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {draft.trigger !== "source" ? (
        <div className="space-y-2">
          <Field label="For">
            <select value={scope.kind} onChange={(e) => { setScope(e.target.value as ScopeKind); }} className={select}>
              <option value="all">Everything</option>
              <option value="zones">These zones (and the zones inside them)</option>
              <option value="resources">These resources</option>
              <option value="tags">Resources with these tags</option>
            </select>
          </Field>
          {scope.kind === "zones" ? (
            <Picker label="Zones of the rule" options={zones} chosen={scope.values ?? []} onChange={(v) => { setScope("zones", v); }} />
          ) : null}
          {scope.kind === "resources" ? (
            <Picker label="Resources of the rule" options={resources} chosen={scope.values ?? []} onChange={(v) => { setScope("resources", v); }} />
          ) : null}
          {scope.kind === "tags" ? (
            <Field label="Tags (separated by commas)">
              <input required value={tags} onChange={(e) => { setTags(e.target.value); }} className={`mt-1 ${inputClass}`} />
            </Field>
          ) : null}
        </div>
      ) : null}
      <div>
        <p className="mono-label mb-1.5 text-faint">Send to</p>
        <Picker
          label="Channels of the rule"
          options={channels.map((c) => ({ value: c.id, label: c.name }))}
          chosen={draft.channel_ids ?? []}
          onChange={(v) => { setDraft({ ...draft, channel_ids: v }); }}
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Wait before the first message" hint="Against flapping: what is over by then sends nothing.">
          <select value={draft.delay_seconds} onChange={(e) => { setDraft({ ...draft, delay_seconds: Number(e.target.value) }); }} className={select}>
            {[0, 60, 120, 300, 600, 1800].map((s) => (
              <option key={s} value={s}>
                {s === 0 ? "No wait" : s < 120 ? `${String(s)} seconds` : `${String(s / 60)} minutes`}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Repeat while it lasts" hint="Until someone acknowledges it.">
          <select value={draft.repeat_minutes} onChange={(e) => { setDraft({ ...draft, repeat_minutes: Number(e.target.value) }); }} className={select}>
            {[0, 30, 60, 240, 1440].map((m) => (
              <option key={m} value={m}>
                {m === 0 ? "Never" : m < 60 ? `Every ${String(m)} minutes` : m === 60 ? "Every hour" : m === 1440 ? "Every day" : `Every ${String(m / 60)} hours`}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={draft.notify_resolved} onChange={(e) => { setDraft({ ...draft, notify_resolved: e.target.checked }); }} className="accent-[var(--ember)]" />
        Send a message when it is resolved
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={draft.enabled} onChange={(e) => { setDraft({ ...draft, enabled: e.target.checked }); }} className="accent-[var(--ember)]" />
        Enabled
      </label>
      <Problem error={save.error} />
      <div className="flex gap-2">
        <button type="submit" disabled={save.isPending} className={primary}>
          {rule ? "Save rule" : "Add rule"}
        </button>
        <button type="button" className={small} onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function scopeText(scope: AlertScope | undefined): string {
  if (!scope || scope.kind === "all") return "";
  const values = scope.values ?? [];
  if (scope.kind === "resources") return ` · ${String(values.length)} resource${values.length === 1 ? "" : "s"}`;
  return ` · ${scope.kind}: ${values.join(", ")}`;
}

function Rules({ rules, channels }: { rules: readonly AlertRule[]; channels: readonly AlertChannel[] }) {
  const [editing, setEditing] = useState<string | null>(null);
  const remove = useChange((ruleId: string) => api.deleteAlertRule(ruleId));
  const standard = useChange(() => sendStandardAlerts(channels.map((c) => c.id)));
  const names = new Map(channels.map((c) => [c.id, c.name]));
  return (
    <section aria-label="Rules" className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h3 className="text-sm font-medium text-fg">Rules</h3>
        {editing === null ? (
          <button type="button" className={small} onClick={() => { setEditing(""); }}>
            New rule
          </button>
        ) : null}
      </div>
      <p className="text-sm text-muted">
        What sends a message. An outage across several resources is one incident and one message.
      </p>
      {editing === "" ? <RuleForm rule={null} channels={channels} onDone={() => { setEditing(null); }} /> : null}
      <ul className="divide-y divide-line rounded-md border border-line">
        {rules.length === 0 ? (
          <li className="flex flex-wrap items-center gap-3 p-3 text-sm text-faint">
            <span className="min-w-0 flex-1">No rules yet: nothing is sent.</span>
            {channels.length > 0 ? (
              <button type="button" className={small} disabled={standard.isPending} onClick={() => { standard.mutate(undefined); }}>
                Add the standard rules
              </button>
            ) : (
              <span>Add a channel first.</span>
            )}
          </li>
        ) : null}
        {rules.map((r) =>
          editing === r.id ? (
            <li key={r.id} className="p-2">
              <RuleForm rule={r} channels={channels} onDone={() => { setEditing(null); }} />
            </li>
          ) : (
            <li key={r.id} className="flex items-center gap-3 p-3 text-sm">
              <span className="min-w-0 flex-1">
                <span className="text-fg">{r.name}</span>
                {!r.enabled ? <span className="mono-label ml-2 text-faint">off</span> : null}
                <span className="block text-xs text-faint">
                  {TRIGGER_LABEL[r.trigger]}
                  {scopeText(r.scope)} →{" "}
                  {(r.channel_ids ?? []).map((c) => names.get(c) ?? "?").join(", ") || "no channel"}
                </span>
              </span>
              <button type="button" className={small} onClick={() => { setEditing(r.id); }}>
                Edit
              </button>
              <button type="button" aria-label={`Delete rule ${r.name}`} className={small} onClick={() => { remove.mutate(r.id); }}>
                Delete
              </button>
            </li>
          ),
        )}
      </ul>
      <Problem error={remove.error ?? standard.error} />
    </section>
  );
}

/** Channels and rules of the alerts (ADR 0023); administrators only. */
export function AlertsPanel() {
  const channels = useQuery({ queryKey: ["alert-channels"], queryFn: ({ signal }) => api.alertChannels(signal) });
  const rules = useQuery({ queryKey: ["alert-rules"], queryFn: ({ signal }) => api.alertRules(signal) });
  return (
    <Panel
      title="Alerts"
      intro="Messages by e-mail, Discord, Slack, Telegram, ntfy or Gotify when something fails, and when it is over. Open alerts are under the bell in the header."
    >
      <div className="space-y-8">
        <Channels channels={channels.data ?? []} />
        <Rules rules={rules.data ?? []} channels={channels.data ?? []} />
      </div>
    </Panel>
  );
}
