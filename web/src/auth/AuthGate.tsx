import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { api, ApiError, type SessionInfo, setCsrfToken } from "../api/client";

function Shell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="grid min-h-svh place-items-center p-6">
      <section className="w-full max-w-sm rounded-2xl border border-line bg-raised p-8">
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
        className="mt-1 w-full rounded-md border border-line bg-bg px-3 py-2 text-sm focus:border-line-strong focus:outline-none"
      />
    </label>
  );
}

function errorText(error: unknown, action: "login" | "setup"): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Wrong username or password.";
    if (error.status === 403) {
      return action === "setup"
        ? "The setup token is wrong, or setup is closed: reload the page."
        : "The server refused the request (origin not allowed).";
    }
    if (error.status === 422) return "Check the fields: the password needs at least 12 characters.";
    if (error.status === 429) return "Too many failed attempts. Wait a few minutes.";
  }
  return "Could not reach the server.";
}

function useSubmit(kind: "login" | "setup", action: () => Promise<SessionInfo>) {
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
        setError(errorText(e, kind));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return { submit, error, busy };
}

function Login() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { submit, error, busy } = useSubmit("login", () => api.login(username, password));
  return (
    <Shell title="Sign in">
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

/** Shows the console only to a signed-in user; otherwise login or first-run setup. */
export function AuthGate({ children }: { children: ReactNode }) {
  const { data, isError } = useQuery({
    queryKey: ["session"],
    queryFn: ({ signal }) => api.session(signal),
    staleTime: Infinity,
  });
  if (isError) {
    return (
      <Shell title="Server unreachable">
        <p className="mt-3 text-sm text-muted">The Nexus3d backend does not respond.</p>
      </Shell>
    );
  }
  if (!data) return null;
  if (!data.authenticated) {
    setCsrfToken(null);
    return data.setup_required ? (
      <Setup tokenRequired={data.setup_token_required} openSeconds={data.setup_open_seconds} />
    ) : (
      <Login />
    );
  }
  setCsrfToken(data.csrf_token ?? null);
  return <>{children}</>;
}
