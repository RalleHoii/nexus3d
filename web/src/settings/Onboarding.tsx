import type { ReactNode } from "react";

import { useSettings } from "./useSettings";
import { Wizard } from "./Wizard";

/** Shows the setup assistant until it was finished or skipped once. */
export function Onboarding({ children }: { children: ReactNode }) {
  const { data, isError } = useSettings();
  if (isError) return <>{children}</>; // the console reports connection problems itself
  if (!data) return null;
  return data.onboarding_done ? <>{children}</> : <Wizard settings={data} />;
}
