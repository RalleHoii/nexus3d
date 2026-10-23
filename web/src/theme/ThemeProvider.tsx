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
  // Until the server has answered, the theme this browser used last.
  const installation = appearance ? appearance.theme_default : recall("theme");
  const id = effectiveTheme(own, installation);
  useEffect(() => {
    applyTheme(id);
    remember("theme", id);
  }, [id]);
  return <ThemeContext value={id}>{children}</ThemeContext>;
}
