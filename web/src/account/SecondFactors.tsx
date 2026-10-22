import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { reload } from "../api/refresh";
import { api, ApiError, type SecondFactors as Factors, type TotpSetup } from "../api/client";
import { createPasskey, passkeyErrorText, passkeysSupported } from "../auth/webauthn";
import { errorText, inputClass } from "../settings/save";
import { download } from "../ui/download";
import { localTime, timeAgo } from "../ui/time";
import { useSecondFactors } from "./factors";
import { QrCode } from "./QrCode";

const button =
  "rounded-md border border-line px-3 py-1.5 text-sm text-fg hover:border-line-strong disabled:opacity-50";
const primary = "rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-60";

/** After a change: the factors, the account and the sign-in state (the requirement). */
function useRefresh() {
  const client = useQueryClient();
  return (factors?: Factors) => {
    if (factors) client.setQueryData(["second-factors"], factors);
    reload(client, ["second-factors", "account", "session"]);
  };
}

function failure(error: unknown): string {
  if (error instanceof ApiError && error.status === 429) return "Too many attempts. Wait a few minutes.";
  return errorText(error);
}

function Alert({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-sm text-down">
      {typeof error === "string" ? error : failure(error)}
    </p>
  );
}

function Block({ title, status, children }: { title: string; status: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="rounded-lg border border-line p-4">
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-medium text-fg">{title}</h3>
        <span className="mono-label text-faint">{status}</span>
      </div>
      <div className="mt-3 space-y-3">{children}</div>
    </section>
  );
}

/** Ten one-time codes, shown once: copy or download, then confirm. */
export function RecoveryCodesView({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const text = `Nexus3d recovery codes (each works once)\n\n${codes.join("\n")}\n`;
  return (
    <div className="space-y-3 rounded-md border border-degraded/40 bg-degraded/5 p-3">
      <p className="text-sm text-fg">
        Save these recovery codes now. They are shown only this once; each signs in once
        when the phone or passkey is not at hand.
      </p>
      <ol aria-label="Recovery codes" className="grid grid-cols-2 gap-x-6 gap-y-1 font-mono text-sm">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={button} onClick={() => { void navigator.clipboard.writeText(text).catch(() => null); }}>
          Copy
        </button>
        <button type="button" className={button} onClick={() => { download(text, "nexus3d-recovery-codes.txt", "text/plain"); }}>
          Download
        </button>
        <button type="button" className={primary} onClick={onDone}>
          I have saved them
        </button>
      </div>
    </div>
  );
}

function PasswordForm({ label, action, busy, error, extra, onSubmit, onCancel }: {
  label: string;
  action: string;
  busy: boolean;
  error: unknown;
  extra?: ReactNode;
  onSubmit: (password: string) => void;
  onCancel: () => void;
}) {
  const [password, setPassword] = useState("");
  return (
    <form
      aria-label={label}
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(password);
      }}
    >
      <label className="block">
        <span className="mono-label text-faint">Your password</span>
        <input
          type="password"
          required
          autoComplete="current-password"
          data-autofocus
          value={password}
          onChange={(e) => { setPassword(e.target.value); }}
          className={`mt-1 ${inputClass}`}
        />
      </label>
      {extra}
      <Alert error={error} />
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className={primary}>
          {action}
        </button>
        <button type="button" onClick={onCancel} className={button}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function CodeInput({ value, onChange, label = "Code from the app" }: {
  value: string;
  onChange: (value: string) => void;
  label?: string;
}) {
  return (
    <label className="block">
      <span className="mono-label text-faint">{label}</span>
      <input
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9 ]{6,7}"
        maxLength={7}
        required
        value={value}
        onChange={(e) => { onChange(e.target.value); }}
        className={`mt-1 w-40 font-mono tracking-widest ${inputClass}`}
      />
    </label>
  );
}

function TotpBlock({ factors, onCodes }: { factors: Factors; onCodes: (codes: string[]) => void }) {
  const refresh = useRefresh();
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [code, setCode] = useState("");
  const [turningOff, setTurningOff] = useState(false);
  const [offCode, setOffCode] = useState("");
  const start = useMutation({ mutationFn: api.setupTotp, onSuccess: setSetup });
  const enable = useMutation({
    mutationFn: api.enableTotp,
    onSuccess: (result) => {
      setSetup(null);
      setCode("");
      refresh();
      onCodes(result.codes);
    },
  });
  const disable = useMutation({
    mutationFn: ({ password, totp }: { password: string; totp: string }) => api.disableTotp(password, totp),
    onSuccess: () => {
      setTurningOff(false);
      setOffCode("");
      refresh();
    },
  });

  if (factors.totp) {
    return (
      <Block title="Authenticator app" status="on">
        <p className="text-sm text-muted">Sign-in asks for a six-digit code from the app.</p>
        {turningOff ? (
          <PasswordForm
            label="Turn off the authenticator app"
            action="Turn off"
            busy={disable.isPending}
            error={disable.error}
            extra={<CodeInput value={offCode} onChange={setOffCode} />}
            onSubmit={(password) => { disable.mutate({ password, totp: offCode.replace(/\s/g, "") }); }}
            onCancel={() => { setTurningOff(false); disable.reset(); }}
          />
        ) : (
          <button type="button" className={button} onClick={() => { setTurningOff(true); }}>
            Turn off…
          </button>
        )}
      </Block>
    );
  }
  return (
    <Block title="Authenticator app" status="off">
      {setup ? (
        <form
          aria-label="Set up the authenticator app"
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            enable.mutate(code.replace(/\s/g, ""));
          }}
        >
          <p className="text-sm text-muted">
            Scan the code with an authenticator app (e.g. Aegis, 2FAS, Google Authenticator,
            1Password), then type the six digits it shows.
          </p>
          <div className="flex flex-wrap items-start gap-4">
            <QrCode text={setup.uri} label="QR code for the authenticator app" />
            <div className="min-w-0 flex-1 space-y-2 text-sm">
              <p className="text-faint">Cannot scan? Type this key into the app:</p>
              <p className="break-words font-mono text-fg" aria-label="Setup key">
                {setup.secret.replace(/(.{4})/g, "$1 ").trim()}
              </p>
            </div>
          </div>
          <CodeInput value={code} onChange={setCode} />
          <Alert error={enable.error} />
          <div className="flex gap-2">
            <button type="submit" disabled={enable.isPending} className={primary}>
              Turn on
            </button>
            <button type="button" className={button} onClick={() => { setSetup(null); enable.reset(); }}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <>
          <p className="text-sm text-muted">A six-digit code from an app on the phone, in addition to the password.</p>
          <Alert error={start.error} />
          <button type="button" className={primary} disabled={start.isPending} onClick={() => { start.mutate(); }}>
            Set up…
          </button>
        </>
      )}
    </Block>
  );
}

function PasskeysBlock({ factors }: { factors: Factors }) {
  const refresh = useRefresh();
  const [name, setName] = useState("");
  const [removing, setRemoving] = useState<string | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  const supported = passkeysSupported();
  const add = useMutation({
    mutationFn: async (label: string) => {
      const options = await api.passkeyOptions();
      let credential;
      try {
        credential = await createPasskey(options);
      } catch (error) {
        throw new Error(passkeyErrorText(error), { cause: error });
      }
      return api.addPasskey(label, credential);
    },
    onSuccess: (next) => {
      setName("");
      setProblem(null);
      refresh(next);
    },
    onError: (error) => {
      setProblem(error instanceof ApiError ? error : error instanceof Error ? error.message : error);
    },
  });
  const remove = useMutation({
    mutationFn: ({ id, password }: { id: string; password: string }) => api.removePasskey(id, password),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });
  return (
    <Block title="Passkeys" status={factors.passkeys.length > 0 ? `${String(factors.passkeys.length)} added` : "none"}>
      <p className="text-sm text-muted">
        A fingerprint, face or security key on this device confirms the sign-in. Passkeys
        work only under this host name.
      </p>
      {factors.passkeys.length > 0 && (
        <ul aria-label="Passkeys" className="divide-y divide-line rounded-md border border-line">
          {factors.passkeys.map((p) => (
            <li key={p.id} className="space-y-2 p-3 text-sm">
              <div className="flex items-center gap-3">
                <span className="min-w-0 flex-1 truncate text-fg">{p.name}</span>
                <span className="text-faint" title={localTime(p.created_at)}>
                  {p.last_used_at ? `used ${timeAgo(p.last_used_at)}` : `added ${timeAgo(p.created_at)}`}
                </span>
                {removing !== p.id && (
                  <button type="button" aria-label={`Remove passkey ${p.name}`} className="mono-label text-muted hover:text-down" onClick={() => { setRemoving(p.id); }}>
                    Remove
                  </button>
                )}
              </div>
              {removing === p.id && (
                <PasswordForm
                  label={`Remove passkey ${p.name}`}
                  action="Remove"
                  busy={remove.isPending}
                  error={remove.error}
                  onSubmit={(password) => { remove.mutate({ id: p.id, password }); }}
                  onCancel={() => { setRemoving(null); remove.reset(); }}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {supported ? (
        <form
          aria-label="Add a passkey"
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate(name.trim() || "Passkey");
          }}
        >
          <label className="block min-w-48 flex-1">
            <span className="mono-label text-faint">Name of the device</span>
            <input
              value={name}
              maxLength={64}
              placeholder="e.g. Laptop, YubiKey"
              onChange={(e) => { setName(e.target.value); }}
              className={`mt-1 ${inputClass}`}
            />
          </label>
          <button type="submit" disabled={add.isPending} className={primary}>
            {add.isPending ? "Waiting for the device…" : "Add a passkey"}
          </button>
        </form>
      ) : (
        <p className="text-sm text-faint">This browser does not support passkeys.</p>
      )}
      <Alert error={problem} />
    </Block>
  );
}

function RecoveryBlock({ factors, onCodes }: { factors: Factors; onCodes: (codes: string[]) => void }) {
  const [asking, setAsking] = useState(false);
  const renew = useMutation({
    mutationFn: api.renewRecoveryCodes,
    onSuccess: (result) => {
      setAsking(false);
      onCodes(result.codes);
    },
  });
  const any = factors.totp || factors.passkeys.length > 0;
  return (
    <Block title="Recovery codes" status={any ? `${String(factors.recovery_codes_left)} left` : "—"}>
      {!any ? (
        <p className="text-sm text-faint">Available once an app or a passkey is set up.</p>
      ) : (
        <>
          <p className="text-sm text-muted">
            {factors.recovery_codes_left === 0
              ? "No unused recovery codes: create some, so a lost phone or key does not lock you out."
              : "For when the phone or the passkey is not at hand. New codes replace the old ones."}
          </p>
          {asking ? (
            <PasswordForm
              label="Create new recovery codes"
              action="Create new codes"
              busy={renew.isPending}
              error={renew.error}
              onSubmit={(password) => { renew.mutate(password); }}
              onCancel={() => { setAsking(false); renew.reset(); }}
            />
          ) : (
            <button type="button" className={button} onClick={() => { setAsking(true); }}>
              Create new codes…
            </button>
          )}
        </>
      )}
    </Block>
  );
}

/** One's second factors (ADR 0021): app, passkeys, recovery codes. */
export function SecondFactorsPanel() {
  const { data, isError } = useSecondFactors();
  const refresh = useRefresh();
  const [codes, setCodes] = useState<string[] | null>(null);
  if (isError) return <p className="text-sm text-down">Could not load the second factors.</p>;
  if (!data) return <p className="text-sm text-muted">Loading…</p>;
  const any = data.totp || data.passkeys.length > 0;
  return (
    <div className="space-y-4">
      {data.required && !any ? (
        <p role="status" className="rounded-md border border-ember/50 bg-ember/10 p-3 text-sm text-fg">
          This installation requires a second factor for administrators. Set one up to use the
          console.
        </p>
      ) : null}
      {codes ? (
        <RecoveryCodesView
          codes={codes}
          onDone={() => {
            setCodes(null);
            refresh();
          }}
        />
      ) : (
        <>
          <TotpBlock factors={data} onCodes={setCodes} />
          <PasskeysBlock factors={data} />
          <RecoveryBlock factors={data} onCodes={setCodes} />
        </>
      )}
    </div>
  );
}
