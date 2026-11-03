import { useState } from "react";

import { useQueryClient } from "@tanstack/react-query";

import { api, type ConsoleSettings, type SourceConfig } from "../api/client";
import { DEFAULT_PROXY_URL } from "../settings/panels";
import { errorText, inputClass, useSave } from "../settings/save";

/** A Docker host, read through its socket proxy (ADR 0014). */
export function DockerForm({ settings, onAdded, onCancel }: {
  settings: ConsoleSettings;
  onAdded: (name: string) => void;
  onCancel?: () => void;
}) {
  const taken = new Set([...settings.sources, ...settings.file_sources].map((s) => s.name));
  const [name, setName] = useState(() => {
    let free = "docker";
    for (let i = 2; taken.has(free); i += 1) free = `docker-${String(i)}`;
    return free;
  });
  const [url, setUrl] = useState(DEFAULT_PROXY_URL);
  const client = useQueryClient();
  const save = useSave((sources: SourceConfig[]) => api.setSources(sources, settings.revision));
  return (
    <form
      aria-label="New Docker host"
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate([...settings.sources, { kind: "docker", name: name.trim(), url: url.trim(), zone: null, merged: true }], {
          onSuccess: () => {
            onAdded(name.trim());
          },
          // Changed elsewhere in the meantime: fetch the current state for the next try.
          onError: () => {
            void client.invalidateQueries({ queryKey: ["settings"] });
          },
        });
      }}
    >
      <p className="text-sm text-muted">
        Nexus3d never gets the Docker socket: it reads through a socket proxy next to Docker that
        allows exactly the reads it needs (see the quickstart, section 3).
      </p>
      <div className="grid grid-cols-[10rem_1fr] gap-3">
        <label className="block">
          <span className="mono-label text-faint">Name</span>
          <input
            aria-label="Name"
            required
            pattern="[a-z0-9][a-z0-9\-]{0,62}"
            title="Lowercase letters, digits and dashes"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
            }}
            className={`mt-1 ${inputClass}`}
          />
        </label>
        <label className="block">
          <span className="mono-label text-faint">Proxy address</span>
          <input
            aria-label="Proxy address"
            required
            value={url}
            onChange={(e) => {
              setUrl(e.target.value);
            }}
            className={`mt-1 font-mono ${inputClass}`}
          />
        </label>
      </div>
      {save.error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(save.error)}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <button type="submit" disabled={save.isPending} className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60">
          {save.isPending ? "Saving…" : "Add Docker host"}
        </button>
        {onCancel ? (
          <button type="button" onClick={onCancel} className="mono-label px-3 py-1.5 text-muted hover:text-fg">
            Cancel
          </button>
        ) : null}
      </div>
    </form>
  );
}
