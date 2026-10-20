import { useEffect, useState } from "react";

import { fetchHealth, type Health } from "./api/client";

type BackendState =
  | { kind: "loading" }
  | { kind: "ok"; health: Health }
  | { kind: "unreachable"; message: string };

function Wordmark() {
  return (
    <span className="inline-flex items-baseline gap-0.5 text-lg font-medium tracking-[-0.01em]">
      Nexus3d
      <span aria-hidden className="caret inline-block h-[0.18em] w-[0.55em] rounded-[1px] bg-ember" />
    </span>
  );
}

function BackendStatus({ state }: { state: BackendState }) {
  const [dot, label, title] =
    state.kind === "ok"
      ? ["bg-healthy", `ok (v${state.health.version})`, undefined]
      : state.kind === "unreachable"
        ? ["bg-down", "unreachable", state.message]
        : ["bg-unknown", "checking…", undefined];

  return (
    <span className="mono-label flex items-center gap-2 text-muted" title={title}>
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      Backend <span className="normal-case text-fg">{label}</span>
    </span>
  );
}

export function App() {
  const [backend, setBackend] = useState<BackendState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((health) => {
        setBackend({ kind: "ok", health });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setBackend({ kind: "unreachable", message: String(error) });
      });
    return () => {
      controller.abort();
    };
  }, []);

  return (
    <div className="flex min-h-svh flex-col">
      <header className="flex items-center justify-between border-b border-line px-6 py-3">
        <Wordmark />
        <BackendStatus state={backend} />
      </header>
      <main className="grid flex-1 place-items-center p-6">
        <section className="w-full max-w-xl rounded-2xl border border-line bg-raised p-8">
          <p className="mono-label text-ember">Pre-alpha</p>
          <h1 className="mt-4 text-3xl font-medium leading-tight tracking-[-0.03em]">
            Your infrastructure, explained.
          </h1>
          <p className="mt-4 leading-relaxed text-muted">
            The topology view and the investigation workflow are not built yet. This page only
            confirms that the console can reach its backend.
          </p>
        </section>
      </main>
    </div>
  );
}
