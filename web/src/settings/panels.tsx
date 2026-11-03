import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import {
  api,
  type ConsoleSettings,
  type DockerSource,
  type ProbeSource,
  type SourceConfig,
} from "../api/client";
import { useSources, useTopology } from "../api/queries";
import { syncHint } from "../ui/syncError";
import { timeAgo } from "../ui/time";
import { ConnectionCheck } from "./ConnectionCheck";
import { Choice, Panel, type PanelProps, Pinned, Submit, TextField } from "./kit";
import { hostname, PRESETS, presetOf, type ProviderPreset } from "./providers";
import { guests, suggestedGuest } from "./guests";
import { inputClass, NAME_HINT, NAME_PATTERN, nameInput, useSave } from "./save";

export type { PanelProps } from "./kit";

const WEBSITES = "websites";
export const DEFAULT_PROXY_URL = "http://socket-proxy:2375";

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
export function SourceCheck({ name }: { name: string }) {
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
      {name}: could not be read ({source.last_sync_error.replace("_", " ")}):{" "}
      {source.last_sync_detail ? `${source.last_sync_detail}; ` : ""}
      {syncHint(source.last_sync_error)}.
    </p>
  ) : (
    <p className="text-sm text-healthy">{name}: read {timeAgo(source.last_sync_at ?? "")}.</p>
  );
}

export function EndpointStatus({ source, names, onRemove }: {
  source: string;
  names: string[];
  onRemove?: (name: string) => void;
}) {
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
          <li key={name} className="flex items-center gap-4 text-sm">
            <span className="min-w-0 flex-1 truncate">{name}</span>
            <span className={`mono-label ${tone}`}>{status ?? "checking…"}</span>
            {onRemove ? (
              <button
                type="button"
                aria-label={`Remove ${name}`}
                onClick={() => {
                  onRemove(name);
                }}
                className="text-faint hover:text-down"
              >
                ✕
              </button>
            ) : null}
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

export function Shadowed({ settings }: { settings: ConsoleSettings }) {
  if (!settings.shadowed_sources.length) return null;
  return (
    <p className="mb-4 text-sm text-degraded">
      Ignored, because <code>nexus.yaml</code> now uses the same name:{" "}
      {settings.shadowed_sources.join(", ")}. Saving here removes them.
    </p>
  );
}

export function WebsitesPanel({ settings, submitLabel, onSaved, onReload }: PanelProps) {
  const { current, name: sourceName } = websitesSource(settings);
  const [urls, setUrls] = useState<string[]>(() => current?.endpoints.map((e) => e.url) ?? [""]);
  const [checked, setChecked] = useState<string[]>([]);
  const save = useSave((sources: SourceConfig[]) => api.setSources(sources, settings.revision));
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
      ? [
          ...others,
          { kind: "probe", name: sourceName, zone: current?.zone ?? WEBSITES, endpoints, confirm_after: current?.confirm_after ?? 2 },
        ]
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
        <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} onReload={onReload} />
      </form>
      {checked.length ? <EndpointStatus source={sourceName} names={checked} /> : null}
    </Panel>
  );
}

interface DockerDraft {
  name: string;
  url: string;
  /** Empty: by default the zone of its guest, else its own name. */
  zone: string;
  /** `<source>/<external id>` of the VM, LXC or host it is; empty: none. */
  runsOn: string;
  /** With runsOn: shown as one resource with that guest. */
  merged: boolean;
}

export function DockerPanel({ settings, submitLabel, onSaved, onReload }: PanelProps) {
  const current = settings.sources.filter((s): s is DockerSource => s.kind === "docker");
  const [hosts, setHosts] = useState<DockerDraft[]>(() =>
    current.map((s) => ({ name: s.name, url: s.url, zone: s.zone ?? "", runsOn: s.runs_on ?? "", merged: s.merged })),
  );
  const resources = useTopology().data?.resources ?? [];
  const sources = useSources().data ?? [];
  const update = (index: number, change: Partial<DockerDraft>) => {
    setHosts(hosts.map((h, i) => (i === index ? { ...h, ...change } : h)));
  };
  const [checked, setChecked] = useState<string[]>([]);
  const save = useSave((sources: SourceConfig[]) => api.setSources(sources, settings.revision));

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const docker: DockerSource[] = hosts
      .filter((h) => h.name.trim() && h.url.trim())
      .map((h) => ({
        kind: "docker",
        name: h.name.trim().toLowerCase(),
        url: h.url.trim(),
        zone: h.zone.trim() || null,
        runs_on: h.runsOn || null,
        merged: h.merged,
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
          {hosts.map((host, index) => {
            const candidates = guests(resources, sources, host.name);
            const suggestion = host.runsOn ? null : suggestedGuest(resources, sources, host.name, candidates);
            const unknown = host.runsOn && !candidates.some((g) => g.ref === host.runsOn);
            return (
              <li key={index} className="space-y-2 rounded-md border border-line p-3">
                <div className="grid grid-cols-[10rem_1fr_auto] items-end gap-2">
                  <TextField
                    label="Name"
                    value={host.name}
                    pattern={NAME_PATTERN}
                    title={NAME_HINT}
                    onChange={(e) => {
                      update(index, { name: nameInput(e.target.value) });
                    }}
                  />
                  <TextField
                    label="Proxy address"
                    value={host.url}
                    onChange={(e) => {
                      update(index, { url: e.target.value });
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
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <label className="block">
                    <span className="mono-label text-faint">Runs on (optional)</span>
                    <select
                      value={host.runsOn}
                      onChange={(e) => {
                        update(index, { runsOn: e.target.value });
                      }}
                      className={`mt-1 ${inputClass}`}
                    >
                      <option value="">Not a guest of another source</option>
                      {unknown ? <option value={host.runsOn}>{host.runsOn} (not read yet)</option> : null}
                      {candidates.map((g) => (
                        <option key={g.ref} value={g.ref}>
                          {g.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <TextField
                    label="Zone (optional)"
                    placeholder={host.runsOn ? "default: the zone of what it runs on" : `default: ${host.name || "its name"}`}
                    value={host.zone}
                    maxLength={100}
                    onChange={(e) => {
                      update(index, { zone: e.target.value });
                    }}
                  />
                </div>
                {host.runsOn ? (
                  <label className="flex items-center gap-2 text-sm text-muted">
                    <input
                      type="checkbox"
                      checked={host.merged}
                      onChange={(e) => {
                        update(index, { merged: e.target.checked });
                      }}
                      className="accent-[var(--ember)]"
                    />
                    One resource with it: its Docker details and containers shown on the guest
                  </label>
                ) : null}
                {suggestion ? (
                  <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
                    Docker on this host calls itself {suggestion.name}. Is it {suggestion.label}?
                    <button
                      type="button"
                      onClick={() => {
                        update(index, { runsOn: suggestion.ref });
                      }}
                      className="mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg"
                    >
                      Yes, it runs on {suggestion.name}
                    </button>
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
        <button
          type="button"
          onClick={() => {
            setHosts([
              ...hosts,
              { name: hosts.length ? `docker-${String(hosts.length + 1)}` : "docker", url: DEFAULT_PROXY_URL, zone: "", runsOn: "", merged: true },
            ]);
          }}
          className="mono-label mt-2 rounded-md border border-line px-2 py-1 text-muted hover:text-fg"
        >
          + Add Docker host
        </button>
        <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} onReload={onReload} />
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

export function AssistantPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const a = settings.assistant;
  const [preset, setPreset] = useState<ProviderPreset>(() => presetOf(a.provider, a.base_url, a.preset));
  const [model, setModel] = useState(a.model ?? "");
  const [baseUrl, setBaseUrl] = useState(a.base_url ?? preset.baseUrl ?? "");
  const [zdr, setZdr] = useState(a.require_zdr);
  const [key, setKey] = useState("");
  const [removeKey, setRemoveKey] = useState(false);
  const [saved, setSaved] = useState(false);
  const save = useSave(api.setAssistant);
  const provider = preset.provider;
  // What the address really is: the chosen preset only while it fits the address.
  const effective = presetOf(provider, provider === "openai-compatible" ? baseUrl.trim() || null : null, preset.id);
  const receiver = provider === "openai-compatible" ? hostname(baseUrl.trim()) : null;
  // A stored key is only used for the provider and address it was entered for.
  const target = provider === "openai-compatible" ? baseUrl.trim().replace(/\/$/, "") || null : null;
  const keyKept = a.api_key_set && provider === a.provider && target === (a.base_url ?? null);

  const choose = (next: ProviderPreset) => {
    // The address follows the preset unless it was typed by hand for a custom server.
    const typed = baseUrl.trim() && !PRESETS.some((p) => p.baseUrl === baseUrl.trim());
    if (next.baseUrl) setBaseUrl(next.baseUrl);
    else if (!typed) setBaseUrl("");
    if (next.provider !== preset.provider || next.id !== preset.id) setModel(next.id === presetOf(a.provider, a.base_url, a.preset).id ? (a.model ?? "") : "");
    if (!next.zdr) setZdr(false);
    setPreset(next);
    setSaved(false);
  };

  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate(
      {
        provider,
        model: model.trim() || null,
        base_url: provider === "openai-compatible" ? baseUrl.trim() || null : null,
        effort: a.effort,
        preset: effective.id,
        require_zdr: Boolean(effective.zdr) && zdr,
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
          <div role="radiogroup" aria-label="Provider" className="grid grid-cols-2 gap-2">
            {PRESETS.map((p) => (
              <label
                key={p.id}
                className="flex cursor-pointer items-start gap-2 rounded-md border border-line p-2.5 hover:border-line-strong has-[:checked]:border-ember has-[:checked]:bg-ember/5"
              >
                <input
                  type="radio"
                  name="provider"
                  checked={preset.id === p.id}
                  onChange={() => {
                    choose(p);
                  }}
                  className="mt-1 accent-[var(--ember)]"
                />
                <span>
                  <span className="block text-sm text-fg">{p.label}</span>
                  <span className="mono-label block text-faint">{p.local ? "on your hardware" : p.provider === "none" ? "rules only" : "hosted"}</span>
                </span>
              </label>
            ))}
          </div>
          <p className={`rounded-md border p-3 text-sm ${effective.local || provider === "none" ? "border-line text-muted" : "border-degraded/40 text-muted"}`}>
            <span className="mono-label block text-faint">Where the data goes</span>
            {effective.destination}
            {receiver ? <span className="mt-1 block font-mono text-xs text-fg">{receiver}</span> : null}
          </p>
          {provider === "openai-compatible" ? (
            <TextField
              label="Server address"
              placeholder={preset.baseUrl ?? "http://192.0.2.10:11434/v1"}
              value={baseUrl}
              onChange={(e) => {
                setBaseUrl(e.target.value);
                setSaved(false);
              }}
            />
          ) : null}
          {preset.local ? (
            <p className="text-xs text-faint">
              Running in a container, 127.0.0.1 is the container itself: enter the address of the machine that runs the model.
            </p>
          ) : null}
          {provider !== "none" ? (
            <>
              <TextField
                label={provider === "anthropic" ? "Model (empty: recommended default)" : "Model"}
                placeholder={preset.model}
                value={model}
                onChange={(e) => { setModel(e.target.value); }}
              />
              {preset.zdr ? (
                <label className="flex items-start gap-2 text-sm text-muted">
                  <input
                    type="checkbox"
                    checked={zdr}
                    onChange={(e) => { setZdr(e.target.checked); }}
                    className="mt-1"
                  />
                  <span>
                    Only providers without data retention (ZDR)
                    <span className="block text-xs text-faint">
                      OpenRouter then routes every request only to endpoints that keep no data. Fewer models are available.
                    </span>
                  </span>
                </label>
              ) : null}
              <TextField
                label={preset.key === "required" ? "API key" : "API key (if the server needs one)"}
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
      {a.active ? <ConnectionCheck /> : null}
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
