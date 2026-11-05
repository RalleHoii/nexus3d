import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type ProxmoxSource, type SourceConfig } from "../api/client";
import { Panel, type PanelProps, Submit, TextField } from "./kit";
import { Shadowed, SourceCheck } from "./panels";
import { errorText, inputClass, NAME_HINT, NAME_PATTERN, nameInput } from "./save";

interface Draft {
  name: string;
  url: string;
  tokenId: string;
  ca: string;
  /** A new secret to store; empty keeps the stored one. */
  secret: string;
  /** Where its nodes, VMs and containers stand in the views; empty: grouped by the source. */
  zone: string;
  /** Changed by hand: no longer follows the name. */
  zoneTouched: boolean;
}

/** Settings → Proxmox (ADR 0031): nodes, VMs and containers through the API, read only. */
export function ProxmoxPanel({ settings, submitLabel, onSaved, onReload }: PanelProps) {
  const current = settings.sources.filter((s): s is ProxmoxSource => s.kind === "proxmox");
  const [hosts, setHosts] = useState<Draft[]>(() =>
    current.map((s) => ({
      name: s.name,
      url: s.url,
      tokenId: s.token_id,
      ca: s.ca ?? "",
      secret: "",
      zone: s.zone ?? "",
      zoneTouched: true,
    })),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [checked, setChecked] = useState<string[]>([]);
  const client = useQueryClient();
  const tokens = new Set(settings.tokens ?? []);

  const update = (index: number, change: Partial<Draft>) => {
    setSaved(false);
    setHosts(hosts.map((h, i) => (i === index ? { ...h, ...change } : h)));
  };

  const submit = async (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const proxmox: ProxmoxSource[] = hosts
      .filter((h) => h.name.trim() && h.url.trim())
      .map((h) => ({
        kind: "proxmox",
        name: h.name.trim().toLowerCase(),
        url: h.url.trim(),
        token_id: h.tokenId.trim(),
        ca: h.ca.trim() || null,
        zone: h.zone.trim() || null,
      }));
    const sources: SourceConfig[] = [...settings.sources.filter((s) => s.kind !== "proxmox"), ...proxmox];
    setBusy(true);
    setError(null);
    const saving = new Set(proxmox.map((p) => p.name));
    try {
      await api.setSources(sources, settings.revision);
      // Secrets after the sources exist, only for those saved; each goes to the server
      // once and is never shown.
      for (const h of hosts) {
        const name = h.name.trim().toLowerCase();
        if (h.secret.trim() && saving.has(name)) await api.setSourceToken(name, h.secret.trim());
      }
      setHosts(hosts.map((h) => ({ ...h, secret: "" })));
      setChecked(proxmox.map((p) => p.name));
      setSaved(true);
      onSaved?.();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      // Also after a failure halfway: the next save starts from what is stored.
      await client.invalidateQueries();
    }
  };

  return (
    <Panel
      title="Proxmox VE"
      intro={
        <>
          Reads nodes, virtual machines and containers with their status and load through the
          Proxmox API, and never changes anything. Create a token for a user with only the role{" "}
          <code>PVEAuditor</code> (Datacenter → Permissions → API Tokens); see{" "}
          <code>docs/quickstart.md</code>. Changing the address, the token ID or the certificate
          removes the stored secret: enter it again (so it is never sent elsewhere).
        </>
      }
    >
      <Shadowed settings={settings} />
      <form
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        {hosts.length === 0 ? <p className="text-sm text-faint">No Proxmox host yet.</p> : null}
        <ul className="space-y-5">
          {hosts.map((host, index) => {
            const stored = tokens.has(host.name.trim().toLowerCase());
            return (
              <li key={index} className="space-y-2 rounded-md border border-line p-3">
                <div className="grid grid-cols-[10rem_1fr_auto] items-end gap-2">
                  <TextField
                    label="Name"
                    value={host.name}
                    pattern={NAME_PATTERN}
                    title={NAME_HINT}
                    onChange={(e) => {
                      const name = nameInput(e.target.value);
                      update(index, host.zoneTouched ? { name } : { name, zone: name });
                    }}
                  />
                  <TextField
                    label="API address"
                    placeholder="https://pve.example:8006"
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
                <div className="grid grid-cols-2 gap-2">
                  <TextField
                    label="Token ID"
                    placeholder="nexus@pve!read"
                    value={host.tokenId}
                    onChange={(e) => {
                      update(index, { tokenId: e.target.value });
                    }}
                  />
                  <TextField
                    label={stored ? "Token secret (stored; enter to replace)" : "Token secret"}
                    type="password"
                    autoComplete="off"
                    value={host.secret}
                    onChange={(e) => {
                      update(index, { secret: e.target.value });
                    }}
                  />
                </div>
                <TextField
                  label="Zone"
                  placeholder="empty: grouped by this source"
                  value={host.zone}
                  maxLength={100}
                  onChange={(e) => {
                    update(index, { zone: e.target.value, zoneTouched: true });
                  }}
                />
                <label className="block text-sm">
                  <span className="mono-label text-faint">Certificate authority (optional, PEM)</span>
                  <textarea
                    className={`${inputClass} mt-1 h-20 font-mono text-xs`}
                    placeholder="-----BEGIN CERTIFICATE----- … (Proxmox's own: /etc/pve/pve-root-ca.pem)"
                    value={host.ca}
                    onChange={(e) => {
                      update(index, { ca: e.target.value });
                    }}
                  />
                </label>
              </li>
            );
          })}
        </ul>
        <button
          type="button"
          onClick={() => {
            setHosts([
              ...hosts,
              {
                name: hosts.length ? `pve-${String(hosts.length + 1)}` : "pve",
                url: "",
                tokenId: "",
                ca: "",
                secret: "",
                // Its own district in the views, named like the source until changed.
                zone: hosts.length ? `pve-${String(hosts.length + 1)}` : "pve",
                zoneTouched: false,
              },
            ]);
          }}
          className="mono-label mt-2 rounded-md border border-line px-2 py-1 text-muted hover:text-fg"
        >
          + Add Proxmox host
        </button>
        <Submit label={submitLabel} busy={busy} error={error} saved={saved} onReload={onReload} />
        {error ? <p className="sr-only">{errorText(error)}</p> : null}
      </form>
      <div className="mt-3 space-y-1">
        {checked.map((name) => (
          <SourceCheck key={name} name={name} />
        ))}
      </div>
    </Panel>
  );
}
