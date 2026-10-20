import { useEffect, useState } from "react";

import { fetchHealth, type Health } from "./api";

type BackendState =
  | { kind: "loading" }
  | { kind: "ok"; health: Health }
  | { kind: "unreachable"; message: string };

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
    <main>
      <h1>Nexus3d</h1>
      <p className="muted">Pre-alpha. Nothing to see yet.</p>
      <p>
        Backend:{" "}
        {backend.kind === "loading" && <span className="muted">checking…</span>}
        {backend.kind === "ok" && (
          <span className="status-ok">ok (v{backend.health.version})</span>
        )}
        {backend.kind === "unreachable" && (
          <span className="status-down" title={backend.message}>
            unreachable
          </span>
        )}
      </p>
    </main>
  );
}
