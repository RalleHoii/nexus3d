import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { type AgentAddress, api, type Server, type ServerJoin } from "../api/client";
import { reload } from "../api/refresh";
import { localTime, timeAgo } from "../ui/time";
import { Panel } from "./kit";
import { errorText, inputClass } from "./save";
import { AGENT_IMAGE, isLoopback, joinCommands } from "./servers";

const small = "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";
const primary = "rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60";
const NAME = /^[a-z0-9][a-z0-9-]{0,62}$/;

const STATE: Record<Server["state"], { label: string; tone: string }> = {
  waiting: { label: "waiting for its agent", tone: "text-degraded" },
  connected: { label: "connected", tone: "text-healthy" },
  disconnected: { label: "disconnected", tone: "text-down" },
  revoked: { label: "revoked", tone: "text-faint" },
};

function useServers(waiting: boolean) {
  return useQuery({
    queryKey: ["servers"],
    queryFn: ({ signal }) => api.servers(signal),
    // While a join snippet is open, look for the agent every two seconds.
    refetchInterval: waiting ? 2000 : false,
  });
}

function Copy({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className={small}
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
        });
      }}
    >
      {copied ? "Copied" : label}
    </button>
  );
}

const TAILNET_EXAMPLE = "https://nexus3d.<your-tailnet>.ts.net";

/** Where a server in another network reaches the console (ADR 0036): the Tailscale
 * profile of the compose file, or a gateway of one's own (deploy/agent-gateway). */
function OtherNetwork({ address }: { address: AgentAddress | undefined }) {
  const client = useQueryClient();
  const [text, setText] = useState<string | null>(null);
  const shown = text ?? address?.url ?? "";
  const save = useMutation({
    mutationFn: (url: string | null) => api.setAgentAddress(url),
    onSuccess: (saved) => {
      client.setQueryData(["agent-address"], saved);
      setText(null);
    },
  });
  return (
    <div className="mt-3 space-y-3 text-sm text-muted">
      <ol className="list-decimal space-y-2 pl-5">
        <li>
          On the machine Nexus3d runs on, join your tailnet (an auth key from the Tailscale admin console, HTTPS
          certificates turned on there):
          <pre className="mt-1 overflow-x-auto rounded-md border border-line bg-bg p-2 font-mono text-xs text-fg">
            TS_AUTHKEY=tskey-auth-… docker compose --profile tailscale up -d{"\n"}docker compose exec tailscale tailscale serve status
          </pre>
          <span className="text-xs text-faint">
            The second line shows the address. Only the agents&apos; connection is passed on; the console stays where
            it is, and nothing is opened to the internet.
          </span>
        </li>
        <li>
          <label className="block">
            <span className="text-fg">Address servers reach the console at</span>
            <input
              aria-label="Address servers reach the console at"
              value={shown}
              placeholder={TAILNET_EXAMPLE}
              disabled={address?.pinned}
              onChange={(e) => { setText(e.target.value); }}
              className={`mt-1 font-mono ${inputClass}`}
            />
          </label>
          {address?.pinned ? (
            <span className="text-xs text-faint">Set by NEXUS3D_AGENT_URL.</span>
          ) : (
            <button
              type="button"
              className={`${small} mt-2`}
              disabled={save.isPending || text === null}
              onClick={() => { save.mutate(shown.trim() || null); }}
            >
              Save address
            </button>
          )}
          {save.error ? <p role="alert" className="mt-1 text-sm text-down">{errorText(save.error)}</p> : null}
        </li>
        <li>
          On the server, install Tailscale and sign in to the same tailnet:
          <pre className="mt-1 overflow-x-auto rounded-md border border-line bg-bg p-2 font-mono text-xs text-fg">
            curl -fsSL https://tailscale.com/install.sh | sh &amp;&amp; sudo tailscale up
          </pre>
        </li>
        <li>Run the command below there.</li>
      </ol>
      <p className="text-xs text-faint">
        Without Tailscale: a gateway of your own with a public name that passes only the agents&apos; path, from the
        servers&apos; addresses only (<span className="font-mono">deploy/agent-gateway</span>); enter its address
        above.
      </p>
    </div>
  );
}

function Join({ join, server, onDone }: { join: ServerJoin; server: Server | undefined; onDone: () => void }) {
  const [form, setForm] = useState<"run" | "compose">("run");
  const [lan, setLan] = useState(true);
  const lanId = useId();
  const address = useQuery({ queryKey: ["agent-address"], queryFn: ({ signal }) => api.agentAddress(signal) }).data;
  const [chosen, setChosen] = useState<"same" | "other" | null>(null);
  const where = chosen ?? (address?.url ? "other" : "same");
  const origin = where === "other" ? address?.url ?? null : window.location.origin;
  const commands = origin ? joinCommands(origin, join.token, { lan }) : null;
  const connected = server?.state === "connected";
  const local = where === "same" && isLoopback(window.location.hostname);
  return (
    <section aria-label={`Join ${join.server.name}`} className="mt-4 rounded-lg border border-line p-4">
      <h3 className="text-sm text-fg">Start the agent on {join.server.name}</h3>
      <p className="mt-1 text-sm text-muted">
        On that server, run this once. The token is shown only now and works for an hour; afterwards the agent signs
        in with its own key, which never leaves the server.
      </p>
      <div role="group" aria-label="Where the server is" className="mt-3 flex flex-wrap gap-2">
        {(
          [
            ["same", "In this network"],
            ["other", "In another network"],
          ] as const
        ).map(([value, label]) => (
          <button key={value} type="button" aria-pressed={where === value} className={`${small} aria-pressed:border-ember aria-pressed:text-fg`} onClick={() => { setChosen(value); }}>
            {label}
          </button>
        ))}
      </div>
      {where === "other" ? <OtherNetwork address={address} /> : null}
      <div role="group" aria-label="Form" className="mt-3 flex gap-2">
        {(["run", "compose"] as const).map((f) => (
          <button key={f} type="button" aria-pressed={form === f} className={`${small} aria-pressed:border-ember aria-pressed:text-fg`} onClick={() => { setForm(f); }}>
            {f === "run" ? "docker run" : "Compose"}
          </button>
        ))}
      </div>
      <div className="mt-3 flex items-start gap-2">
        <input
          id={lanId}
          type="checkbox"
          checked={lan}
          onChange={(e) => { setLan(e.target.checked); }}
          className="mt-1 accent-ember"
        />
        <label htmlFor={lanId} className="text-sm text-muted">
          <span className="text-fg">Find the devices on this server&apos;s network</span>
          <span className="block text-xs text-faint">
            Runs the agent in the host&apos;s network, so it can read which devices the host talks to. It sends
            nothing to them and still opens no port; names come from the server&apos;s DNS.
          </span>
        </label>
      </div>
      {local ? (
        <p role="alert" className="mt-3 rounded-md border border-degraded/40 px-3 py-2 text-sm text-degraded">
          This page is open as {window.location.hostname}: on another server that is the server itself, so the agent
          would not find the console. Open the console by the address the server reaches it at (e.g. its LAN address)
          and add the server again.
        </p>
      ) : null}
      {commands ? (
        <pre className="mt-2 overflow-x-auto rounded-md border border-line bg-bg p-3 font-mono text-xs text-fg">{commands[form]}</pre>
      ) : (
        <p className="mt-2 text-sm text-faint">The command appears once the address is saved.</p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-3">
        {commands ? <Copy text={commands[form]} label="Copy" /> : null}
        <span className="text-xs text-faint">
          Image <span className="font-mono">{AGENT_IMAGE}</span>, signed, for amd64, arm64 and armv7.
        </span>
      </div>
      <p role="status" className={`mt-3 text-sm ${connected ? "text-healthy" : "text-muted"}`}>
        {connected
          ? `Connected: ${String(server.containers)} ${server.containers === 1 ? "container" : "containers"} found`
          : "Waiting for the agent…"}
      </p>
      {connected ? null : (
        <p className="mt-1 text-xs text-faint">
          Nothing after a minute? On the server, <span className="font-mono">docker logs nexus3d-agent</span>: the first
          line shows the address it connects to, each <span className="font-mono">disconnected</span> line why it failed.
        </p>
      )}
      <button type="button" className={`${small} mt-3`} onClick={onDone}>
        Done
      </button>
    </section>
  );
}

const DISCOVERY: Record<Server["discovery"]["state"], string> = {
  off: "Device discovery is off.",
  disconnected: "Device discovery starts when the agent is connected.",
  unsupported: "This agent does not offer device discovery: an older version, or NEXUS3D_DISCOVERY=off on the server.",
  waiting: "Looking for devices…",
  failing: "The last look for devices failed; the devices found before stay for a day.",
  container_only: "The agent sees only its container network. Start it with --network host to find devices.",
  active: "",
};

function plural(n: number, one: string, many: string): string {
  return `${String(n)} ${n === 1 ? one : many}`;
}

/** Devices around the server (ADR 0027): on or off, and the ones excluded. */
function Discovery({ server }: { server: Server }) {
  const client = useQueryClient();
  const d = server.discovery;
  const change = useMutation({
    // Changes, not the whole list: nothing excluded meanwhile elsewhere is undone.
    mutationFn: (change: { enabled?: boolean; include?: string[] }) => api.setDiscovery(server.name, change),
    onSettled: () => {
      reload(client, ["servers", "settings", "sources", "topology"]);
    },
  });
  const earlier = d.devices && d.state !== "active" && d.state !== "off" ? ` ${plural(d.devices, "device", "devices")} found before stay for a day.` : "";
  const text =
    d.state === "active" ? `${plural(d.devices, "device", "devices")} found on its network.` : DISCOVERY[d.state] + (d.state === "failing" ? "" : earlier);
  return (
    <div className="mt-1 text-xs text-faint">
      <div className="flex flex-wrap items-center gap-2">
        <span>{text}</span>
        {server.fixed ? null : (
          <button
            type="button"
            className={small}
            disabled={change.isPending}
            onClick={() => { change.mutate({ enabled: !d.enabled }); }}
          >
            {d.enabled ? "Turn discovery off" : "Turn discovery on"}
          </button>
        )}
      </div>
      {d.excluded.length ? (
        <details className="mt-1">
          <summary className="cursor-pointer">{plural(d.excluded.length, "device excluded", "devices excluded")}</summary>
          <ul aria-label={`Excluded on ${server.name}`} className="mt-1 space-y-1">
            {d.excluded.map((e) => (
              <li key={e.mac} className="flex flex-wrap items-center gap-2">
                <span className="text-muted">{e.name ?? e.mac}</span>
                {e.name ? <span className="font-mono">{e.mac}</span> : null}
                {server.fixed ? null : (
                  <button
                    type="button"
                    className={small}
                    disabled={change.isPending}
                    onClick={() => {
                      change.mutate({ include: [e.mac] });
                    }}
                  >
                    Include again
                  </button>
                )}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {change.error ? (
        <p role="alert" className="mt-1 text-sm text-down">
          {errorText(change.error)}
        </p>
      ) : null}
    </div>
  );
}

function Row({ server, onJoin }: { server: Server; onJoin: (join: ServerJoin) => void }) {
  const client = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [confirm, setConfirm] = useState<"revoke" | "remove" | null>(null);
  const act = useMutation({
    mutationFn: async (what: "token" | "revoke" | "remove") => {
      if (what === "token") onJoin(await api.newJoinToken(server.name));
      else if (what === "revoke") await api.revokeServer(server.name);
      else await api.removeServer(server.name);
    },
    onMutate: () => {
      setError(null);
    },
    onError: setError,
    onSettled: () => {
      setConfirm(null);
      reload(client, ["servers", "settings", "sources", "topology"]);
    },
  });
  const state = STATE[server.state];
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <span className="text-sm text-fg">{server.name}</span>
          {server.zone ? <span className="ml-2 text-xs text-faint">in {server.zone}</span> : null}
          <span className={`ml-3 mono-label ${state.tone}`}>{state.label}</span>
        </div>
        <div className="flex gap-2">
          <button type="button" className={small} disabled={act.isPending} onClick={() => { act.mutate("token"); }}>
            New join token
          </button>
          {server.state !== "revoked" && server.state !== "waiting" ? (
            <button type="button" className={small} disabled={act.isPending} onClick={() => { setConfirm("revoke"); }}>
              Revoke
            </button>
          ) : null}
          {!server.fixed ? (
            <button type="button" className={small} disabled={act.isPending} onClick={() => { setConfirm("remove"); }}>
              Remove
            </button>
          ) : null}
        </div>
      </div>
      <p className="mt-1 text-xs text-faint">
        {server.containers} {server.containers === 1 ? "container" : "containers"}
        {server.version ? ` · agent ${server.version}` : ""}
        {server.last_seen_at ? (
          <>
            {" · last contact "}
            <time dateTime={server.last_seen_at} title={localTime(server.last_seen_at)}>
              {timeAgo(server.last_seen_at)}
            </time>
          </>
        ) : null}
        {server.fixed ? " · declared in nexus.yaml" : ""}
      </p>
      <Discovery server={server} />
      {confirm ? (
        <div role="alertdialog" aria-label={`${confirm === "revoke" ? "Revoke" : "Remove"} ${server.name}`} className="mt-2 flex flex-wrap items-center gap-2 rounded-md border border-line p-2 text-sm">
          <span className="text-muted">
            {confirm === "revoke"
              ? "Disconnect the agent now and refuse its key? It can join again only with a new token."
              : "Remove the server, its key and what was read from it?"}
          </span>
          <button type="button" className={primary} onClick={() => { act.mutate(confirm); }}>
            {confirm === "revoke" ? "Revoke" : "Remove"}
          </button>
          <button type="button" className={small} onClick={() => { setConfirm(null); }}>
            Cancel
          </button>
        </div>
      ) : null}
      {error ? (
        <p role="alert" className="mt-1 text-sm text-down">
          {errorText(error)}
        </p>
      ) : null}
    </li>
  );
}

/** Settings → Servers: hosts read through a Nexus3d agent (ADR 0025). */
export function ServersPanel() {
  const client = useQueryClient();
  const nameId = useId();
  const zoneId = useId();
  const [join, setJoin] = useState<ServerJoin | null>(null);
  const servers = useServers(join !== null);
  const [name, setName] = useState("");
  const [zone, setZone] = useState("");
  const add = useMutation({
    mutationFn: () => api.addServer({ name: name.trim(), zone: zone.trim() || null }),
    onSuccess: (created) => {
      setJoin(created);
      setName("");
      setZone("");
    },
    onSettled: () => {
      reload(client, ["servers", "settings"]);
    },
  });
  const valid = NAME.test(name.trim());
  return (
    <Panel
      title="Servers"
      intro={
        <>
          A small agent on each server reads its containers and connects out to this console, so it works behind a
          router without opening a port. It can only read: a fixed list of operations, never commands or changes.
          It also shows the devices its server talks to on the network; any of them can be excluded.
        </>
      }
    >
      {servers.data?.length ? (
        <ul aria-label="Servers" className="divide-y divide-line">
          {servers.data.map((s) => (
            <Row key={s.name} server={s} onJoin={setJoin} />
          ))}
        </ul>
      ) : servers.isPending ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : (
        <p className="text-sm text-muted">No servers yet.</p>
      )}
      {join ? (
        <Join
          join={join}
          server={servers.data?.find((s) => s.name === join.server.name)}
          onDone={() => {
            setJoin(null);
          }}
        />
      ) : (
        <form
          aria-label="Add server"
          className="mt-5 flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (valid) add.mutate();
          }}
        >
          <div>
            <label htmlFor={nameId} className="mono-label text-faint">
              Server name
            </label>
            <input id={nameId} value={name} placeholder="pve-01" onChange={(e) => { setName(e.target.value); }} className={`mt-1 ${inputClass}`} />
          </div>
          <div>
            <label htmlFor={zoneId} className="mono-label text-faint">
              Zone (optional)
            </label>
            <input id={zoneId} value={zone} placeholder="basement" onChange={(e) => { setZone(e.target.value); }} className={`mt-1 ${inputClass}`} />
          </div>
          <button type="submit" className={primary} disabled={!valid || add.isPending}>
            Add server
          </button>
          {name && !valid ? (
            <p className="w-full text-xs text-faint">Lower-case letters, digits and dashes, starting with a letter or digit.</p>
          ) : null}
          {add.error ? (
            <p role="alert" className="w-full text-sm text-down">
              {errorText(add.error)}
            </p>
          ) : null}
        </form>
      )}
    </Panel>
  );
}
