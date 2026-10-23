import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";

import { ApiError } from "./api/client";
import { AuthGate } from "./auth/AuthGate";
import { Console } from "./console/Console";
import { Onboarding } from "./settings/Onboarding";
import { ThemeProvider } from "./theme/ThemeProvider";

// Dev-only; the import is dropped from production builds.
const PerfHarness = import.meta.env.DEV
  ? lazy(() => import("./scene/PerfHarness").then((m) => ({ default: m.PerfHarness })))
  : null;

function createClient(): QueryClient {
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      // An expired session anywhere sends the user back to the sign-in screen.
      onError: (error) => {
        if (error instanceof ApiError && error.status === 401) {
          void client.invalidateQueries({ queryKey: ["session"] });
        }
      },
    }),
  });
  return client;
}

export function App({ client }: { client?: QueryClient }) {
  const [queryClient] = useState(() => client ?? createClient());
  const perfCount = Number(new URLSearchParams(window.location.search).get("perf") ?? 0);

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
      {PerfHarness && perfCount > 0 ? (
        <Suspense fallback={null}>
          <PerfHarness count={perfCount} />
        </Suspense>
      ) : (
        <AuthGate>
          <Onboarding>
            <Console />
          </Onboarding>
        </AuthGate>
      )}
      </ThemeProvider>
    </QueryClientProvider>
  );
}
