import type { ReactNode } from "react";

import { useRole } from "../auth/session";
import { useSettings } from "./useSettings";
import { Wizard } from "./Wizard";

/** Shows the setup assistant to administrators until it was finished or skipped once. */
export function Onboarding({ children }: { children: ReactNode }) {
  const { data, isError } = useSettings();
  const role = useRole();
  if (isError) return <>{children}</>; // the console reports connection problems itself
  if (!data) return null;
  return data.onboarding_done || role !== "admin" ? <>{children}</> : <Wizard settings={data} />;
}
