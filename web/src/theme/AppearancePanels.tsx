import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type ConsoleSettings, type SessionInfo } from "../api/client";
import { useSession } from "../auth/session";
import { Panel, type PanelProps } from "../settings/kit";
import { errorText } from "../settings/save";
import { ThemePicker } from "./ThemePicker";
import { systemLight } from "./useTheme";
import { THEMES, type ThemeId } from "./themes";

function known(value: string | null | undefined): ThemeId | null {
  return value && value in THEMES ? (value as ThemeId) : null;
}

/** The account dialog: one's own theme, on every device. Applied as it is chosen. */
export function MyTheme() {
  const client = useQueryClient();
  const session = useSession().data;
  const installation = client.getQueryData<{ theme_default: string | null }>(["appearance"]);
  const fallback = known(installation?.theme_default);
  // Shown at once; the session follows with the saved value.
  const [chosen, setChosen] = useState<ThemeId | null>(known(session?.theme));
  const save = useMutation({
    mutationFn: (theme: ThemeId | null) => api.setMyTheme(theme),
    onMutate: (theme) => {
      const before = known(client.getQueryData<SessionInfo>(["session"])?.theme);
      client.setQueryData<SessionInfo>(["session"], (s) => (s ? { ...s, theme } : s));
      return { before };
    },
    onError: (_error, _theme, context) => {
      setChosen(context?.before ?? null);
      void client.invalidateQueries({ queryKey: ["session"] });
    },
  });
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">
        How the console and the 3D views look for you. Stored with your account. The meaning stays the same in
        every theme; status is always shown by shape too.
      </p>
      <ThemePicker
        name="my-theme"
        value={chosen}
        onChange={(theme) => {
          setChosen(theme);
          save.mutate(theme);
        }}
        automatic={{
          label: "The installation's",
          hint: fallback ? `Now ${THEMES[fallback].label}, as an administrator chose.` : "Now Neon night.",
        }}
      />
      {systemLight() && !chosen && (fallback === null || !THEMES[fallback].light) ? (
        <p className="text-xs text-muted">Your system prefers light colours: Miniature or Black and white may suit you.</p>
      ) : null}
      {save.error ? (
        <p role="alert" className="text-sm text-down">
          {errorText(save.error)}
        </p>
      ) : null}
    </div>
  );
}

/** Settings → Appearance: the installation's theme, for accounts without their own. */
export function AppearancePanel({ settings }: PanelProps) {
  const client = useQueryClient();
  const [value, setValue] = useState<ThemeId | null>(known(settings.appearance.theme_default));
  const save = useMutation({
    mutationFn: (theme: ThemeId | null) => api.setAppearance(theme),
    onSuccess: (next: ConsoleSettings) => {
      client.setQueryData(["settings"], next);
      client.setQueryData(["appearance"], { theme_default: next.appearance.theme_default });
    },
    onError: () => {
      setValue(known(settings.appearance.theme_default)); // the stored one
    },
  });
  return (
    <Panel
      title="Appearance"
      intro="The theme of this installation: for the sign-in page and every account that has not chosen its own (each account can, in its account dialog)."
    >
      <ThemePicker
        name="installation-theme"
        value={value}
        onChange={(theme) => {
          setValue(theme);
          save.mutate(theme);
        }}
        automatic={{ label: "Neon night (the default)", hint: "Accounts can choose another theme for themselves." }}
      />
      <p role="status" className="mt-3 text-sm">
        {save.error ? <span className="text-down">{errorText(save.error)}</span> : save.isSuccess ? <span className="mono-label text-healthy">Saved</span> : null}
      </p>
    </Panel>
  );
}
