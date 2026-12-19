import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { SecondFactorsPanel } from "../account/SecondFactors";
import { api, ApiError, type SessionInfo, setCsrfToken } from "../api/client";
import { ROLE_LABEL, useSession } from "./session";
import { answerWithPasskey, passkeyErrorText, passkeysSupported } from "./webauthn";

function Shell({ title, children, wide = false }: { title: string; children: ReactNode; wide?: boolean }) {
  return (
    <main className="grid min-h-svh place-items-center p-6">
      <section className={`w-full ${wide ? "max-w-xl" : "max-w-sm"} rounded-2xl border border-line bg-raised p-8`}>
        <p className="inline-flex items-baseline gap-0.5 text-lg font-medium tracking-[-0.01em]">
          Nexus3d
          <span aria-hidden className="inline-block h-[0.18em] w-[0.55em] rounded-[1px] bg-ember" />
        </p>
        <h1 className="mt-6 text-2xl font-medium tracking-[-0.02em]">{title}</h1>
        {children}
      </section>
    </main>
  );
}

function Field({ label, ...input }: { label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block">
      <span className="mono-label text-faint">{label}</span>
      <input
        {...input}
        required
        className="mt-1 w-full rounded-md border border-line-control bg-bg px-3 py-2 text-sm focus:border-ember focus:outline-none focus:ring-1 focus:ring-ember"
      />
    </label>
  );
}

type Action = "login" | "setup" | "second" | "invite";

function errorText(error: unknown, action: Action): string {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return action === "second" ? "That code does not match. Try the next one." : "Wrong username or password.";
    }
    if (error.status === 403) {
      if (action === "invite") return "This invitation is used, expired or revoked.";
      return action === "setup"
        ? "The setup token is wrong, or setup is closed: reload the page."
        : "The server refused the request (origin not allowed).";
    }
    if (error.status === 409 && action === "invite") return "This username is taken.";
    if (error.status === 422) {
      return error.detail && action === "invite"
        ? error.detail
        : "Check the fields: the password needs at least 12 characters.";
    }
    if (error.status === 429) {
      return action === "invite"
        ? "Too many attempts from this address. Wait a few minutes."
        : "Too many failed attempts. Wait a few minutes.";
    }
  }
  return "Could not reach the server.";
}

function useSubmit(kind: Action, action: () => Promise<SessionInfo>) {
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = (event: React.SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    action()
      .then((session) => {
        client.setQueryData(["session"], session);
      })
      .catch((e: unknown) => {
        setError(e instanceof Error && !(e instanceof ApiError) && e.message ? e.message : errorText(e, kind));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return { submit, error, busy };
}

const SSO_FAILURE: Record<string, string> = {
  not_linked: "The provider signed you in, but no account here is linked to it. Sign in with your password once and link it under Account → Password.",
  provider_refused: "The provider did not sign you in.",
  wrong_browser: "The sign-in was started in another browser or tab, or took too long. Try again.",
  expired_flow: "The sign-in took too long or was already used. Try again.",
  provider_unavailable: "The provider could not be reached.",
};

/** Why single sign-on failed, from the address the console was sent back to; read once. */
function useSsoFailure(): string | null {
  const [reason] = useState(() => {
    const code = new URLSearchParams(window.location.search).get("sso");
    if (code === null) return null;
    window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    return SSO_FAILURE[code] ?? "Single sign-on failed. An administrator finds the reason in the audit log.";
  });
  return reason;
}

function Login({ portalRefused = false, sso = null }: { portalRefused?: boolean; sso?: string | null }) {
  const ssoFailure = useSsoFailure();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { submit, error, busy } = useSubmit("login", () => api.login(username, password));
  return (
    <Shell title="Sign in">
      {portalRefused ? (
        <p role="status" className="mt-4 text-sm text-degraded">
          Your sign-in portal named an account that does not exist here. Ask an administrator to invite it under
          the same name, or sign in with a password.
        </p>
      ) : null}
      {ssoFailure ? (
        <p role="alert" className="mt-4 text-sm text-down">
          {ssoFailure}
        </p>
      ) : null}
      {sso ? (
        <a
          href="/api/v1/auth/oidc/start"
          className="mt-6 block w-full rounded-md border border-line px-3 py-2 text-center text-sm text-fg hover:border-line-strong"
        >
          Sign in with {sso}
        </a>
      ) : null}
      <form onSubmit={submit} className="mt-6 space-y-4">
        <Field label="Username" autoComplete="username" value={username} onChange={(e) => { setUsername(e.target.value); }} />
        <Field label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => { setPassword(e.target.value); }} />
        {error && <p role="alert" className="text-sm text-down">{error}</p>}
        <button type="submit" disabled={busy} className="w-full rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60">
          Sign in
        </button>
      </form>
    </Shell>
  );
}

function Setup({ tokenRequired, openSeconds }: { tokenRequired: boolean; openSeconds: number }) {
  const [token, setToken] = useState("");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const { submit, error, busy } = useSubmit("setup", () =>
    api.setup(tokenRequired ? token : null, username, password),
  );
  const minutes = Math.max(1, Math.ceil(openSeconds / 60));
  return (
    <Shell title="Welcome to Nexus3d">
      <p className="mt-3 text-sm text-muted">
        Create the administrator account. Next, a short setup assistant helps you choose what
        to watch.
      </p>
      {tokenRequired ? (
        <div className="mt-4 rounded-md border border-line bg-bg p-3 text-sm text-muted">
          <p className="text-fg">This installation needs its setup token.</p>
          <p className="mt-1">
            Nexus3d printed it to its log at start-up, in a line with <code>setup token</code>.
            Open the log of the container, e.g. under <em>Logs</em> in your hosting panel or with{" "}
            <code>docker compose logs nexus3d</code>.
          </p>
        </div>
      ) : (
        <p className="mt-4 rounded-md border border-line bg-bg p-3 text-sm text-muted">
          Setup is open for about {minutes} more {minutes === 1 ? "minute" : "minutes"}. After
          that, it needs the setup token from the server log.
        </p>
      )}
      <form onSubmit={submit} className="mt-6 space-y-4">
        {tokenRequired && (
          <Field label="Setup token" autoComplete="off" value={token} onChange={(e) => { setToken(e.target.value); }} />
        )}
        <Field label="Username" autoComplete="username" value={username} onChange={(e) => { setUsername(e.target.value); }} />
        <Field label="Password (at least 12 characters)" type="password" autoComplete="new-password" minLength={12} value={password} onChange={(e) => { setPassword(e.target.value); }} />
        {error && <p role="alert" className="text-sm text-down">{error}</p>}
        <button type="submit" disabled={busy} className="w-full rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60">
          Create account
        </button>
      </form>
    </Shell>
  );
}

const linkButton = "mono-label text-muted hover:text-fg";

function signOut(client: ReturnType<typeof useQueryClient>) {
  void api
    .logout()
    .catch(() => null)
    .then(() => {
      client.removeQueries({ predicate: (q) => q.queryKey[0] !== "session" });
      client.setQueryData(["session"], { authenticated: false, setup_required: false });
    });
}

/** The second sign-in step (ADR 0021): a code, a passkey or a recovery code. */
function SecondStep({ username }: { username: string }) {
  const client = useQueryClient();
  const [mode, setMode] = useState<"code" | "recovery">("code");
  const [code, setCode] = useState("");
  const { submit, error, busy } = useSubmit("second", () =>
    mode === "code" ? api.finishWithCode(code.replace(/\s/g, "")) : api.finishWithRecoveryCode(code.trim()),
  );
  const passkey = useSubmit("second", async () => {
    const options = await api.passkeySignInOptions();
    let answer;
    try {
      answer = await answerWithPasskey(options);
    } catch (e) {
      throw new Error(passkeyErrorText(e), { cause: e });
    }
    return api.finishWithPasskey(answer);
  });
  return (
    <Shell title="Second step">
      <p className="mt-3 text-sm text-muted">
        Password correct for <span className="text-fg">{username}</span>. Confirm it is you.
      </p>
      {passkeysSupported() && (
        <form onSubmit={passkey.submit} className="mt-6">
          <button type="submit" disabled={passkey.busy} className="w-full rounded-md border border-line-strong px-3 py-2 text-sm text-fg hover:border-ember disabled:opacity-60">
            {passkey.busy ? "Waiting for the passkey…" : "Use a passkey"}
          </button>
          {passkey.error && <p role="alert" className="mt-2 text-sm text-down">{passkey.error}</p>}
        </form>
      )}
      <form onSubmit={submit} className="mt-6 space-y-4">
        {mode === "code" ? (
          <Field
            label="Code from the authenticator app"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9 ]{6,7}"
            maxLength={7}
            autoFocus
            value={code}
            onChange={(e) => { setCode(e.target.value); }}
          />
        ) : (
          <Field
            label="Recovery code"
            autoComplete="off"
            autoFocus
            value={code}
            onChange={(e) => { setCode(e.target.value); }}
          />
        )}
        {error && <p role="alert" className="text-sm text-down">{error}</p>}
        <button type="submit" disabled={busy} className="w-full rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60">
          Confirm
        </button>
      </form>
      <div className="mt-4 flex justify-between gap-3">
        <button
          type="button"
          className={linkButton}
          onClick={() => {
            setMode(mode === "code" ? "recovery" : "code");
            setCode("");
          }}
        >
          {mode === "code" ? "Use a recovery code" : "Use the app"}
        </button>
        <button type="button" className={linkButton} onClick={() => { signOut(client); }}>
          Cancel
        </button>
      </div>
    </Shell>
  );
}

function dropInvite() {
  const url = new URL(window.location.href);
  url.searchParams.delete("invite");
  window.history.replaceState(null, "", url);
}

/** `/?invite=<token>`: choose a username and a password, once (ADR 0020). */
function AcceptInvitation({ token, onLeave }: { token: string; onLeave: () => void }) {
  const info = useQuery({
    queryKey: ["invitation", token],
    queryFn: ({ signal }) => api.invitation(token, signal),
    retry: false,
    // Look-ups are throttled per address (ADR 0020): once is enough.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { submit, error, busy } = useSubmit("invite", async () => {
    const session = await api.acceptInvitation(token, username, password);
    dropInvite();
    onLeave();
    return session;
  });
  if (info.isPending) return null;
  if (!info.data?.valid) {
    return (
      <Shell title="Invitation not valid">
        <p className="mt-3 text-sm text-muted">
          {info.isError && info.error instanceof ApiError && info.error.status === 429
            ? "Too many attempts. Wait a few minutes."
            : "This link is used, expired or revoked. Ask an administrator for a new one."}
        </p>
        <button type="button" className={`mt-6 ${linkButton}`} onClick={() => { dropInvite(); onLeave(); }}>
          Go to sign-in
        </button>
      </Shell>
    );
  }
  return (
    <Shell title="Join Nexus3d">
      <p className="mt-3 text-sm text-muted">
        You are invited as <span className="text-fg">{info.data.role ? ROLE_LABEL[info.data.role] : ""}</span>.
        Choose a username and a password.
      </p>
      <form onSubmit={submit} className="mt-6 space-y-4">
        <Field label="Username" autoComplete="username" pattern="[A-Za-z0-9][A-Za-z0-9._\-]{0,63}" value={username} onChange={(e) => { setUsername(e.target.value); }} />
        <Field label="Password (at least 12 characters)" type="password" autoComplete="new-password" minLength={12} value={password} onChange={(e) => { setPassword(e.target.value); }} />
        {error && <p role="alert" className="text-sm text-down">{error}</p>}
        <button type="submit" disabled={busy} className="w-full rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-60">
          Create account
        </button>
      </form>
    </Shell>
  );
}

/** An administrator must set up a second factor before using the console. */
function RequiredSetup({ done, onContinue }: { done: boolean; onContinue: () => void }) {
  const client = useQueryClient();
  return (
    <Shell title="Set up a second factor" wide>
      <p className="mt-3 text-sm text-muted">
        This installation requires administrators to confirm their sign-in with a second
        factor.
      </p>
      <div className="mt-6">
        <SecondFactorsPanel />
      </div>
      <div className="mt-6 flex items-center justify-between">
        <button type="button" className={linkButton} onClick={() => { signOut(client); }}>
          Sign out
        </button>
        <button type="button" disabled={!done} onClick={onContinue} className="rounded-md bg-ember px-3 py-2 text-sm font-medium text-bg disabled:opacity-40">
          Continue to the console
        </button>
      </div>
    </Shell>
  );
}

/** Shows the console only to a signed-in user; otherwise login, the second step,
 * an invitation or first-run setup. */
export function AuthGate({ children }: { children: ReactNode }) {
  const { data, isError } = useSession();
  const [invite, setInvite] = useState(() => new URLSearchParams(window.location.search).get("invite"));
  // Stays until the user continues, so recovery codes are not lost to a re-render.
  const [settingUp, setSettingUp] = useState(false);
  if (data?.authenticated && data.needs_second_factor && !settingUp) setSettingUp(true);
  if (isError) {
    return (
      <Shell title="Server unreachable">
        <p className="mt-3 text-sm text-muted">The Nexus3d backend does not respond.</p>
      </Shell>
    );
  }
  if (!data) return null;
  if (data.pending_second_factor) {
    setCsrfToken(data.csrf_token ?? null);
    return <SecondStep username={data.username ?? ""} />;
  }
  if (!data.authenticated) {
    setCsrfToken(null);
    if (invite && !data.setup_required) {
      return <AcceptInvitation token={invite} onLeave={() => { setInvite(null); }} />;
    }
    return data.setup_required ? (
      <Setup tokenRequired={data.setup_token_required} openSeconds={data.setup_open_seconds} />
    ) : (
      <Login portalRefused={data.portal_refused} sso={data.sso_name ?? null} />
    );
  }
  setCsrfToken(data.csrf_token ?? null);
  if (invite) {
    // Signed in already: the link has no use here, and its token leaves the address bar.
    dropInvite();
    setInvite(null);
  }
  if (settingUp) {
    return <RequiredSetup done={!data.needs_second_factor} onContinue={() => { setSettingUp(false); }} />;
  }
  return <>{children}</>;
}
