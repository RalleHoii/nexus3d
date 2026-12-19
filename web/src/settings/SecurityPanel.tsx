import { useState } from "react";

import { useSecondFactors } from "../account/factors";
import { api } from "../api/client";
import { Choice, Panel, type PanelProps, Pinned, Submit } from "./kit";
import { useSave } from "./save";
import { UpdatesSection } from "./Updates";

/** Require a second factor of administrators (ADR 0021). */
export function SecurityPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const [required, setRequired] = useState(settings.require_2fa_admins);
  const save = useSave(api.setSecurity);
  const mine = useSecondFactors().data;
  const ownMissing = mine !== undefined && !mine.totp && mine.passkeys.length === 0;
  return (
    <Panel
      title="Security"
      intro="Administrators can change everything Nexus3d reads from. A second factor (an authenticator app or a passkey) keeps a stolen password from being enough."
    >
      {settings.require_2fa_pinned ? (
        <Pinned what="NEXUS3D_REQUIRE_2FA_ADMINS" />
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(required, { onSuccess: () => onSaved?.() });
          }}
        >
          <div className="space-y-2">
            <Choice
              name="require-2fa"
              checked={required}
              onChange={() => { setRequired(true); }}
              label="Administrators must use a second factor"
              hint="An administrator without one can only set it up after signing in."
            />
            <Choice
              name="require-2fa"
              checked={!required}
              onChange={() => { setRequired(false); }}
              label="A second factor is optional"
              hint="Everyone can still turn one on under Account."
            />
          </div>
          <p className="mt-3 text-sm text-faint">
            Lost every factor? Another administrator resets it under Users, or on the host:{" "}
            <code className="font-mono text-muted">nexus3d reset-2fa &lt;username&gt;</code>.
          </p>
          <Submit
            label={submitLabel}
            busy={save.isPending}
            error={save.error}
            saved={save.isSuccess}
            disabled={required && !settings.require_2fa_admins && ownMissing}
            hint="Set up your own second factor first (your name at the top right, then Two-factor)."
          />
        </form>
      )}
      <EgressSection settings={settings} onSaved={onSaved} />
      <UpdatesSection />
    </Panel>
  );
}

/** Where checks, alert channels and the AI may connect besides the internet (finding 1
 * of 2026-11-05). Some addresses never: link-local and cloud metadata, multicast,
 * Nexus3d's own port, its internal services. */
function EgressSection({ settings, onSaved }: Omit<PanelProps, "submitLabel">) {
  const egress = settings.egress ?? { lan: true, loopback: false, networks: [], lan_pinned: false, loopback_pinned: false };
  const [lan, setLan] = useState(egress.lan);
  const [loopback, setLoopback] = useState(egress.loopback);
  const [networks, setNetworks] = useState(egress.networks.join("\n"));
  const save = useSave(api.setEgress);
  return (
    <section aria-label="Outbound checks" className="mt-8 border-t border-line pt-6">
      <h3 className="text-base text-fg">What checks may reach</h3>
      <p className="mt-1 text-sm text-muted">
        Websites, checks by hand, alert channels with a server of their own and the AI&apos;s address go out
        from where Nexus3d runs. The internet is always allowed; never allowed are link-local and cloud metadata
        addresses (169.254.169.254), multicast, Nexus3d itself and its socket proxy. Operators cannot change this.
      </p>
      <form
        className="mt-3 space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          const list = networks.split(/[\s,]+/).map((n) => n.trim()).filter(Boolean);
          save.mutate({ lan, loopback, networks: list }, { onSuccess: () => onSaved?.() });
        }}
      >
        <label className="flex items-start gap-3">
          <input
            type="checkbox"
            checked={lan}
            disabled={egress.lan_pinned}
            onChange={(e) => { setLan(e.target.checked); }}
            className="mt-1 accent-[var(--ember)]"
          />
          <span>
            <span className="text-sm text-fg">Private networks (your LAN)</span>
            <span className="mt-0.5 block text-sm text-muted">
              10.x, 172.16–31.x, 192.168.x, fd00::/8 and the shared space 100.64.0.0/10.
              {egress.lan_pinned ? " Fixed by the server's configuration (NEXUS3D_EGRESS_LAN)." : ""}
            </span>
          </span>
        </label>
        <label className="block">
          <span className="mono-label text-faint">Only these private networks (optional, one per line)</span>
          <textarea
            value={networks}
            disabled={!lan}
            onChange={(e) => { setNetworks(e.target.value); }}
            rows={3}
            placeholder="192.168.1.0/24"
            className="mt-1 w-full rounded-md border border-line-control bg-bg px-3 py-2 font-mono text-sm text-fg disabled:opacity-60"
          />
        </label>
        <label className="flex items-start gap-3">
          <input
            type="checkbox"
            checked={loopback}
            disabled={egress.loopback_pinned}
            onChange={(e) => { setLoopback(e.target.checked); }}
            className="mt-1 accent-[var(--ember)]"
          />
          <span>
            <span className="text-sm text-fg">This machine (127.0.0.1, localhost)</span>
            <span className="mt-0.5 block text-sm text-muted">
              For a model or mail relay on the same host. Nexus3d&apos;s own port stays refused.
              {egress.loopback_pinned ? " Fixed by the server's configuration (NEXUS3D_EGRESS_LOOPBACK)." : ""}
            </span>
          </span>
        </label>
        <Submit label="Save rules" busy={save.isPending} error={save.error} saved={save.isSuccess} />
      </form>
    </section>
  );
}
