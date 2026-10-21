import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import {
  api,
  ApiError,
  type AssistantUpdate,
  type ConsoleSettings,
  type DockerSource,
  type ProbeSource,
  type SourceConfig,
} from "../api/client";
import { timeAgo } from "../ui/time";

const WEBSITES = "websites";
const DEFAULT_PROXY_URL = "http://socket-proxy:2375";

/** Saves through `action`, then refreshes everything the settings affect. */
function useSave<T>(action: (value: T) => Promise<ConsoleSettings>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: action,
    onSuccess: (settings) => {
      client.setQueryData(["settings"], settings);
      void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "settings" && q.queryKey[0] !== "session" });
    },
  });
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.detail) return error.detail;
    if (error.status === 409) return "This setting is fixed by the server's configuration.";
  }
  return "Saving failed. Check the connection and try again.";
}

export interface PanelProps {
  settings: ConsoleSettings;
  /** Label of the primary button, e.g. "Save" or "Save and continue". */
  submitLabel: string;
  onSaved?: () => void;
}

export function Panel({ title, intro, children }: { title: string; intro: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h2 className="text-xl font-medium tracking-[-0.02em]">{title}</h2>
      <div className="mt-2 text-sm text-muted">{intro}</div>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function Pinned({ what }: { what: string }) {
  return (
    <p className="rounded-md border border-line bg-bg p-3 text-sm text-muted">
      Fixed by the server's configuration ({what}). Change it there.
    </p>
  );
}

function Submit({ label, busy, error, saved }: { label: string; busy: boolean; error: unknown; saved: boolean }) {
  return (
    <div className="mt-5 flex items-center gap-3">
      <button
        type="submit"
        disabled={busy}
        className="rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60"
      >
        {busy ? "Saving…" : label}
      </button>
      {saved && !busy && !error ? <span className="mono-label text-healthy">Saved</span> : null}
      {error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
    </div>
  );
}

const inputClass =
  "w-full rounded-md border border-line bg-bg px-3 py-2 text-sm focus:border-line-strong focus:outline-none";

function TextField({ label, ...input }: { label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      <span className="mono-label text-faint">{label}</span>
      <input {...input} className={`mt-1 ${inputClass}`} />
    </label>
  );
}

function Choice({ name, checked, onChange, label, hint }: {
  name: string;
  checked: boolean;
  onChange: () => void;
  label: string;
  hint?: string;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-md border border-line p-3 has-checked:border-ember">
      <input type="radio" name={name} checked={checked} onChange={onChange} className="mt-1 accent-[var(--ember)]" />
      <span>
        <span className="text-sm text-fg">{label}</span>
        {hint ? <span className="mt-0.5 block text-sm text-muted">{hint}</span> : null}
      </span>
    </label>
  );
}

// --- Demo ---

export function DemoPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const [enabled, setEnabled] = useState(settings.demo.enabled);
  const save = useSave(api.setDemo);
  return (
    <Panel
      title="Demo"
      intro="A fictional self-hoster with two VPS and a home server. Useful to try failures and investigations without touching anything real. It runs next to your own sources."
    >
      {settings.demo.pinned ? (
        <Pinned what="NEXUS3D_DEMO" />
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(enabled, { onSuccess: () => onSaved?.() });
          }}
        >
          <div className="space-y-2">
            <Choice name="demo" checked={enabled} onChange={() => { setEnabled(true); }} label="Show the demo" />
            <Choice name="demo" checked={!enabled} onChange={() => { setEnabled(false); }} label="Only my own infrastructure" />
          </div>
          <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} />
        </form>
      )}
    </Panel>
  );
}

// --- Sources ---

function otherSources(settings: ConsoleSettings, keep: (s: SourceConfig) => boolean): SourceConfig[] {
  return settings.sources.filter(keep);
}

function endpointName(url: string, taken: Set<string>): string {
  let base = url;
  try {
    const parsed = new URL(url);
    base = parsed.host + (parsed.pathname === "/" ? "" : parsed.pathname.replace(/\/$/, ""));
  } catch {
    // Not a URL yet; the server explains what is wrong.
  }
  let name = base.slice(0, 190) || "site";
  for (let i = 2; taken.has(name); i += 1) name = `${base.slice(0, 190)}-${String(i)}`;
  taken.add(name);
  return name;
}

/** Status of the source in the inventory: shown after saving, refreshed while checks run. */
function SourceCheck({ name }: { name: string }) {
  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: ({ signal }) => api.sources(signal),
    refetchInterval: 2000,
  });
  const source = sources.data?.find((s) => s.name === name);
  if (!source || (!source.last_sync_at && !source.last_sync_error)) {
    return <p className="mono-label text-faint">Checking {name}…</p>;
  }
  return source.last_sync_error ? (
    <p className="text-sm text-down">
      {name}: could not be read ({source.last_sync_error.replace("_", " ")}).
    </p>
  ) : (
    <p className="text-sm text-healthy">{name}: read {timeAgo(source.last_sync_at ?? "")}.</p>
  );
}

function EndpointStatus({ source, names }: { source: string; names: string[] }) {
  const topology = useQuery({
    queryKey: ["topology"],
    queryFn: ({ signal }) => api.topology(signal),
    refetchInterval: 2000,
  });
  // The source appears with its first check, which runs after saving.
  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: ({ signal }) => api.sources(signal),
    refetchInterval: 2000,
  });
  const sourceId = sources.data?.find((s) => s.name === source)?.id;
  const byName = new Map(
    (topology.data?.resources ?? [])
      .filter((r) => r.source_id === sourceId && r.external_id.startsWith("site:"))
      .map((r) => [r.external_id.slice("site:".length), r.status]),
  );
  return (
    <ul className="mt-3 space-y-1" aria-label="Check results">
      {names.map((name) => {
        const status = byName.get(name);
        const tone =
          status === "healthy" ? "text-healthy" : status === "degraded" ? "text-degraded" : status === "down" ? "text-down" : "text-faint";
        return (
          <li key={name} className="flex justify-between gap-4 text-sm">
            <span className="truncate">{name}</span>
            <span className={`mono-label ${tone}`}>{status ?? "checking…"}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** The console's probe source, or a free name for a new one (nexus.yaml may use "websites"). */
function websitesSource(settings: ConsoleSettings): { current: ProbeSource | undefined; name: string } {
  const current = settings.sources.find((s): s is ProbeSource => s.kind === "probe");
  if (current) return { current, name: current.name };
  const taken = new Set([...settings.file_sources, ...settings.sources].map((s) => s.name));
  let name = WEBSITES;
  for (let i = 2; taken.has(name); i += 1) name = `${WEBSITES}-${String(i)}`;
  return { current, name };
}

function Shadowed({ settings }: { settings: ConsoleSettings }) {
  if (!settings.shadowed_sources.length) return null;
  return (
    <p className="mb-4 text-sm text-degraded">
      Ignored, because <code>nexus.yaml</code> now uses the same name:{" "}
      {settings.shadowed_sources.join(", ")}. Saving here removes them.
    </p>
  );
}

export function WebsitesPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const { current, name: sourceName } = websitesSource(settings);
  const [urls, setUrls] = useState<string[]>(() => current?.endpoints.map((e) => e.url) ?? [""]);
  const [checked, setChecked] = useState<string[]>([]);
  const save = useSave(api.setSources);
  const fromFile = settings.file_sources.filter((s) => s.kind === "probe");

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const taken = new Set<string>();
    const endpoints = urls
      .map((u) => u.trim())
      .filter(Boolean)
      .map((url) => {
        const existing = current?.endpoints.find((e) => e.url === url);
        const name = existing && !taken.has(existing.name) ? existing.name : endpointName(url, taken);
        taken.add(name);
        return { ...(existing ?? {}), name, url, expect_status: existing?.expect_status ?? [] };
      });
    const others = otherSources(settings, (s) => s !== current);
    const sources: SourceConfig[] = endpoints.length
      ? [...others, { kind: "probe", name: sourceName, zone: current?.zone ?? WEBSITES, endpoints }]
      : others;
    save.mutate(sources, {
      onSuccess: () => {
        setChecked(endpoints.map((e) => e.name));
        onSaved?.();
      },
    });
  };

  return (
    <Panel
      title="Websites and services"
      intro="Addresses Nexus3d checks every 30 seconds: HTTP status, DNS and the TLS certificate. It only sends GET requests and never reads the page content."
    >
      <Shadowed settings={settings} />
      {fromFile.length ? (
        <p className="mb-4 text-sm text-muted">
          Also checked, from <code>nexus.yaml</code>: {fromFile.map((s) => s.name).join(", ")}.
        </p>
      ) : null}
      <form onSubmit={submit}>
        <ul className="space-y-2">
          {urls.map((url, index) => (
            <li key={index} className="flex gap-2">
              <input
                aria-label={`Address ${String(index + 1)}`}
                type="url"
                placeholder="https://example.com"
                value={url}
                onChange={(e) => {
                  setUrls(urls.map((u, i) => (i === index ? e.target.value : u)));
                }}
                className={inputClass}
              />
              <button
                type="button"
                aria-label={`Remove address ${String(index + 1)}`}
                onClick={() => {
                  setUrls(urls.length > 1 ? urls.filter((_, i) => i !== index) : [""]);
                }}
                className="rounded-md border border-line px-2 text-muted hover:text-fg"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() => {
            setUrls([...urls, ""]);
          }}
          className="mono-label mt-2 rounded-md border border-line px-2 py-1 text-muted hover:text-fg"
        >
          + Add address
        </button>
        <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} />
      </form>
      {checked.length ? <EndpointStatus source={sourceName} names={checked} /> : null}
    </Panel>
  );
}

export function DockerPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const current = settings.sources.filter((s): s is DockerSource => s.kind === "docker");
  const [hosts, setHosts] = useState<{ name: string; url: string }[]>(() =>
    current.map((s) => ({ name: s.name, url: s.url })),
  );
  const [checked, setChecked] = useState<string[]>([]);
  const save = useSave(api.setSources);

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const docker: DockerSource[] = hosts
      .filter((h) => h.name.trim() && h.url.trim())
      .map((h) => ({
        kind: "docker",
        name: h.name.trim().toLowerCase(),
        url: h.url.trim(),
        zone: current.find((c) => c.name === h.name)?.zone ?? null,
      }));
    const sources = [...otherSources(settings, (s) => s.kind !== "docker"), ...docker];
    save.mutate(sources, {
      onSuccess: () => {
        setChecked(docker.map((d) => d.name));
        onSaved?.();
      },
    });
  };

  return (
    <Panel
      title="Docker hosts"
      intro={
        <>
          Reads containers, their state and logs. Nexus3d never gets the Docker socket itself:
          it talks to a socket proxy next to it that allows exactly the reads it needs. Without
          that proxy container, skip this step; see <code>docs/quickstart.md</code>.
        </>
      }
    >
      <Shadowed settings={settings} />
      <form onSubmit={submit}>
        {hosts.length === 0 ? <p className="text-sm text-faint">No Docker host yet.</p> : null}
        <ul className="space-y-3">
          {hosts.map((host, index) => (
            <li key={index} className="grid grid-cols-[10rem_1fr_auto] items-end gap-2">
              <TextField
                label="Name"
                value={host.name}
                pattern="[a-z0-9][a-z0-9-]{0,62}"
                title="Lowercase letters, digits and dashes"
                onChange={(e) => {
                  setHosts(hosts.map((h, i) => (i === index ? { ...h, name: e.target.value } : h)));
                }}
              />
              <TextField
                label="Proxy address"
                value={host.url}
                onChange={(e) => {
                  setHosts(hosts.map((h, i) => (i === index ? { ...h, url: e.target.value } : h)));
                }}
              />
              <button
                type="button"
                aria-label={`Remove ${host.name || "host"}`}
                onClick={() => {
                  setHosts(hosts.filter((_, i) => i !== index));
                }}
                className="rounded-md border border-line px-2 py-2 text-muted hover:text-fg"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() => {
            setHosts([...hosts, { name: hosts.length ? `docker-${String(hosts.length + 1)}` : "docker", url: DEFAULT_PROXY_URL }]);
          }}
          className="mono-label mt-2 rounded-md border border-line px-2 py-1 text-muted hover:text-fg"
        >
          + Add Docker host
        </button>
        <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} />
      </form>
      <div className="mt-3 space-y-1">
        {checked.map((name) => (
          <SourceCheck key={name} name={name} />
        ))}
      </div>
    </Panel>
  );
}

// --- AI assistant ---

type Provider = AssistantUpdate["provider"];

export function AssistantPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const a = settings.assistant;
  const [provider, setProvider] = useState<Provider>(a.provider);
  const [model, setModel] = useState(a.model ?? "");
  const [baseUrl, setBaseUrl] = useState(a.base_url ?? "");
  const [key, setKey] = useState("");
  const [removeKey, setRemoveKey] = useState(false);
  const [saved, setSaved] = useState(false);
  const save = useSave(api.setAssistant);
  // A stored key is only used for the provider and address it was entered for.
  const target = provider === "openai-compatible" ? baseUrl.trim().replace(/\/$/, "") || null : null;
  const keyKept = a.api_key_set && provider === a.provider && target === (a.base_url ?? null);

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate(
      {
        provider,
        model: model.trim() || null,
        base_url: provider === "openai-compatible" ? baseUrl.trim() || null : null,
        effort: a.effort,
        api_key: key.trim() || null,
        remove_api_key: removeKey && keyKept && !key.trim(),
      },
      {
        onSuccess: () => {
          setKey("");
          setRemoveKey(false);
          setSaved(true);
          save.reset(); // drops the submitted key from memory
          onSaved?.();
        },
      },
    );
  };

  return (
    <Panel
      title="AI assistant (optional)"
      intro="Without one, investigations end with a rule-based report and nothing leaves this server. With one, the redacted evidence of an investigation is sent to the provider you choose, which then writes the report under the same checks."
    >
      {a.pinned ? (
        <Pinned what="NEXUS3D_LLM_*" />
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-2">
            <Choice name="provider" checked={provider === "none"} onChange={() => { setProvider("none"); }} label="No AI" hint="Rule-based reports only." />
            <Choice name="provider" checked={provider === "anthropic"} onChange={() => { setProvider("anthropic"); }} label="Anthropic (Claude)" hint="Needs an API key from console.anthropic.com." />
            <Choice name="provider" checked={provider === "openai-compatible"} onChange={() => { setProvider("openai-compatible"); }} label="Local model (OpenAI-compatible)" hint="Ollama, LM Studio, vLLM… on your own hardware." />
          </div>
          {provider === "openai-compatible" ? (
            <TextField label="Server address" placeholder="http://192.168.1.10:11434/v1" value={baseUrl} onChange={(e) => { setBaseUrl(e.target.value); }} />
          ) : null}
          {provider !== "none" ? (
            <>
              <TextField
                label={provider === "anthropic" ? "Model (empty: recommended default)" : "Model"}
                value={model}
                onChange={(e) => { setModel(e.target.value); }}
              />
              <TextField
                label={provider === "anthropic" ? "API key" : "API key (if the server needs one)"}
                type="password"
                autoComplete="off"
                placeholder={keyKept ? "Stored. Enter a new key to replace it." : ""}
                value={key}
                onChange={(e) => { setKey(e.target.value); setSaved(false); }}
              />
              {a.api_key_set && !keyKept ? (
                <p className="text-sm text-degraded">
                  The stored key belongs to another provider or address and is not used here.
                  Enter the key for this one.
                </p>
              ) : null}
              {keyKept ? (
                <label className="flex items-center gap-2 text-sm text-muted">
                  <input type="checkbox" checked={removeKey} onChange={(e) => { setRemoveKey(e.target.checked); }} />
                  Remove the stored key
                </label>
              ) : null}
              <p className="text-sm text-faint">
                The key is stored on this server and is never shown again, not even to you.
              </p>
            </>
          ) : null}
          <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={saved} />
        </form>
      )}
    </Panel>
  );
}

// --- Reverse proxy ---

export function ProxyPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const p = settings.proxy;
  // Suggested during setup only; later the stored choice stands.
  const [behind, setBehind] = useState(p.behind_proxy || (p.detected && !settings.onboarding_done));
  const save = useSave(api.setProxy);
  return (
    <Panel
      title="Reverse proxy"
      intro="Hosting panels such as Coolify, and proxies such as Traefik, Caddy or nginx, forward each visitor's address. Nexus3d needs it to slow down password guessing per visitor and to show it in the audit log."
    >
      {p.pinned ? (
        <Pinned what="NEXUS3D_FORWARDED_ALLOW_IPS" />
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(behind, { onSuccess: () => onSaved?.() });
          }}
        >
          {p.detected ? (
            <p className="mb-3 text-sm text-healthy">This page reached Nexus3d through a proxy.</p>
          ) : null}
          <div className="space-y-2">
            <Choice
              name="proxy"
              checked={behind}
              onChange={() => { setBehind(true); }}
              label="Visitors reach Nexus3d only through a reverse proxy"
              hint="Trusts the forwarded address from proxies on private networks."
            />
            <Choice
              name="proxy"
              checked={!behind}
              onChange={() => { setBehind(false); }}
              label="Visitors connect directly"
            />
          </div>
          <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} />
        </form>
      )}
    </Panel>
  );
}
