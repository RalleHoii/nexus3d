import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api, type ConsoleSettings, type ManualSource, type ProbeSource, type ResourceType } from "../api/client";
import { parseAddress } from "../manage/address";
import { DockerForm } from "../manage/DockerForm";
import { ServersPanel } from "./ServersPanel";
import { RESOURCE_TYPES, TYPE_LABEL } from "../topology/vocabulary";
import { useAutofocus } from "../ui/useAutofocus";
import { Panel } from "./kit";
import { EndpointStatus } from "./panels";
import { errorText, inputClass } from "./save";

const LABEL = "mono-label text-faint";

function Remove({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <button type="button" aria-label={`Remove ${label}`} onClick={onRemove} className="text-faint hover:text-down">
      ✕
    </button>
  );
}

/**
 * Setup step 2: websites, devices and Docker hosts on one page. Each one is added on
 * its own, at once (the same calls as "+ Add" in the console).
 */
export function WatchStep({ settings, onNext }: { settings: ConsoleSettings; onNext: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  useAutofocus(root);
  const client = useQueryClient();
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [type, setType] = useState<ResourceType>("device");
  const [address, setAddress] = useState("");
  const [error, setError] = useState<{ where: "website" | "device" | "removal"; error: unknown } | null>(null);
  const [busy, setBusy] = useState(false);
  const [docker, setDocker] = useState(false);
  const [agent, setAgent] = useState(false);

  const shadowed = new Set(settings.shadowed_sources);
  const sites = settings.sources.filter((s): s is ProbeSource => s.kind === "probe" && !shadowed.has(s.name));
  const manual = settings.sources.filter((s): s is ManualSource => s.kind === "manual" && !shadowed.has(s.name));
  const hosts = settings.sources.filter((s) => s.kind === "docker" && !shadowed.has(s.name));
  const parsed = parseAddress(address);

  const run = (where: "website" | "device", action: () => Promise<unknown>, reset: () => void) => {
    setBusy(true);
    setError(null);
    action().then(
      () => {
        reset();
        setBusy(false);
        void client.invalidateQueries();
      },
      (e: unknown) => {
        setBusy(false);
        setError({ where, error: e });
      },
    );
  };
  const remove = (action: () => Promise<unknown>) => {
    setError(null);
    action().then(
      () => { void client.invalidateQueries(); },
      (e: unknown) => { setError({ where: "removal", error: e }); },
    );
  };

  return (
    <Panel
      title="What should Nexus3d watch?"
      intro="Add a few things now; everything else later with “+ Add” in the console. Nexus3d only reads: a status line, a port that answers, the containers Docker reports."
    >
      <div ref={root}>
      <section aria-label="Websites" className="space-y-2">
        <h3 className="text-sm font-medium">Websites</h3>
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            run("website", () => api.addWebsite(url.trim()), () => { setUrl(""); });
          }}
        >
          <input
            aria-label="Website address"
            type="url"
            required
            data-autofocus
            value={url}
            onChange={(e) => { setUrl(e.target.value); }}
            placeholder="https://shop.example/health"
            className={`font-mono ${inputClass}`}
          />
          <button type="submit" disabled={busy} className="shrink-0 rounded-md border border-line-strong px-3 text-sm text-fg hover:border-ember disabled:opacity-50">
            Add website
          </button>
        </form>
        {error?.where === "website" ? <p role="alert" className="text-sm text-down">{errorText(error.error)}</p> : null}
        {sites.map((s) => (
          <EndpointStatus
            key={s.name}
            source={s.name}
            names={s.endpoints.map((e) => e.name)}
            onRemove={(endpoint) => { remove(() => api.deleteWebsite(s.name, endpoint)); }}
          />
        ))}
      </section>

      <section aria-label="Devices and services" className="mt-6 space-y-2">
        <h3 className="text-sm font-medium">Devices and services</h3>
        <form
          className="grid grid-cols-[1fr_8rem_1fr_auto] items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if ("error" in parsed) return;
            run(
              "device",
              () => api.addManual({ name: name.trim(), type, check: parsed.check, depends_on: [], attributes: {} }),
              () => { setName(""); setAddress(""); },
            );
          }}
        >
          <label className="block">
            <span className={LABEL}>Name</span>
            <input aria-label="Name" required value={name} onChange={(e) => { setName(e.target.value); }} placeholder="router" className={`mt-1 ${inputClass}`} />
          </label>
          <label className="block">
            <span className={LABEL}>Type</span>
            <select aria-label="Type" value={type} onChange={(e) => { setType(e.target.value as ResourceType); }} className={`mt-1 ${inputClass}`}>
              {RESOURCE_TYPES.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
            </select>
          </label>
          <label className="block">
            <span className={LABEL}>Address (optional)</span>
            <input
              aria-label="Address"
              aria-invalid={"error" in parsed ? true : undefined}
              value={address}
              onChange={(e) => { setAddress(e.target.value); }}
              placeholder="192.0.2.10:22"
              className={`mt-1 font-mono ${inputClass}`}
            />
          </label>
          <button type="submit" disabled={busy || "error" in parsed} className="h-[38px] rounded-md border border-line-strong px-3 text-sm text-fg hover:border-ember disabled:opacity-50">
            Add
          </button>
        </form>
        {"error" in parsed ? <p className="text-xs text-down">{parsed.error}</p> : null}
        {error?.where === "device" ? <p role="alert" className="text-sm text-down">{errorText(error.error)}</p> : null}
        <ul aria-label="Devices added" className="space-y-1">
          {manual.flatMap((s) =>
            (s.resources ?? []).map((r) => (
              <li key={`${s.name}/${r.name}`} className="flex items-center justify-between gap-3 text-sm">
                <span className="truncate">
                  {r.name} <span className="mono-label text-faint">{TYPE_LABEL[r.type]}</span>
                </span>
                <Remove label={r.name} onRemove={() => { remove(() => api.deleteManual(s.name, r.name)); }} />
              </li>
            )),
          )}
        </ul>
      </section>

      {error?.where === "removal" ? <p role="alert" className="mt-3 text-sm text-down">{errorText(error.error)}</p> : null}

      <section aria-label="Docker hosts" className="mt-6">
        {hosts.length ? (
          <p className="text-sm text-muted">
            Docker: {hosts.map((h) => h.name).join(", ")}
          </p>
        ) : null}
        {docker ? (
          <div className="mt-2 rounded-md border border-line p-4">
            <DockerForm
              settings={settings}
              onAdded={() => {
                setDocker(false);
                void client.invalidateQueries();
              }}
              onCancel={() => { setDocker(false); }}
            />
          </div>
        ) : (
          <button type="button" onClick={() => { setDocker(true); }} className="mono-label text-muted hover:text-fg">
            + Add a Docker host
          </button>
        )}
        {agent ? (
          <div className="mt-2 rounded-md border border-line p-4">
            <ServersPanel />
          </div>
        ) : (
          <button type="button" onClick={() => { setAgent(true); }} className="mono-label ml-4 text-muted hover:text-fg">
            + Add a server in another network (agent)
          </button>
        )}
      </section>

      <button type="button" onClick={onNext} className="mt-6 rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg">
        Continue
      </button>
      </div>
    </Panel>
  );
}
