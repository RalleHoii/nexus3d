import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";

import { Console } from "./console/Console";

// Dev-only; the import is dropped from production builds.
const PerfHarness = import.meta.env.DEV
  ? lazy(() => import("./scene/PerfHarness").then((m) => ({ default: m.PerfHarness })))
  : null;

export function App({ client }: { client?: QueryClient }) {
  const [queryClient] = useState(() => client ?? new QueryClient());
  const perfCount = Number(new URLSearchParams(window.location.search).get("perf") ?? 0);

  return (
    <QueryClientProvider client={queryClient}>
      {PerfHarness && perfCount > 0 ? (
        <Suspense fallback={null}>
          <PerfHarness count={perfCount} />
        </Suspense>
      ) : (
        <Console />
      )}
    </QueryClientProvider>
  );
}
