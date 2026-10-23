import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";

import { api } from "../api/client";
import { useSession } from "../auth/session";
import { recall, remember } from "../ui/remember";
import { applyTheme, effectiveTheme } from "./themes";
import { ThemeContext } from "./useTheme";

export function ThemeProvider({ children }: { children: ReactNode }) {
  const session = useSession().data;
  const appearance = useQuery({
    queryKey: ["appearance"],
    queryFn: ({ signal }) => api.appearance(signal),
    staleTime: 60_000,
  }).data;
  const own = session?.authenticated ? session.theme : null;
  // Until the server has answered (or if it cannot), the installation's theme as this
  // browser last saw it: never the theme in use, which may be another account's own.
  const installation = appearance ? appearance.theme_default : recall("installation-theme");
  const id = effectiveTheme(own, installation);
  useEffect(() => {
    if (appearance) remember("installation-theme", appearance.theme_default);
  }, [appearance]);
  useEffect(() => {
    applyTheme(id);
    remember("theme", id); // only for the first paint, before React renders
  }, [id]);
  return <ThemeContext value={id}>{children}</ThemeContext>;
}
