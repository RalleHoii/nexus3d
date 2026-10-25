import { useState } from "react";

import { useSecondFactors } from "../account/factors";
import { api } from "../api/client";
import { Choice, Panel, type PanelProps, Pinned, Submit } from "./kit";
import { useSave } from "./save";
import { UpdatesSection } from "./Updates";

/** Require a second factor of administrators (ADR 0021). */
export function SecurityPanel({ settings, submitLabel, onSaved }: PanelProps) {
  const [required, setRequired] = useState(settings.require_2fa_admins);
  const save = useSave(api.setSecurity);
  const mine = useSecondFactors().data;
  const ownMissing = mine !== undefined && !mine.totp && mine.passkeys.length === 0;
  return (
    <Panel
      title="Security"
      intro="Administrators can change everything Nexus3d reads from. A second factor (an authenticator app or a passkey) keeps a stolen password from being enough."
    >
      {settings.require_2fa_pinned ? (
        <Pinned what="NEXUS3D_REQUIRE_2FA_ADMINS" />
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(required, { onSuccess: () => onSaved?.() });
          }}
        >
          <div className="space-y-2">
            <Choice
              name="require-2fa"
              checked={required}
              onChange={() => { setRequired(true); }}
              label="Administrators must use a second factor"
              hint="An administrator without one can only set it up after signing in."
            />
            <Choice
              name="require-2fa"
              checked={!required}
              onChange={() => { setRequired(false); }}
              label="A second factor is optional"
              hint="Everyone can still turn one on under Account."
            />
          </div>
          <p className="mt-3 text-sm text-faint">
            Lost every factor? Another administrator resets it under Users, or on the host:{" "}
            <code className="font-mono text-muted">nexus3d reset-2fa &lt;username&gt;</code>.
          </p>
          <Submit
            label={submitLabel}
            busy={save.isPending}
            error={save.error}
            saved={save.isSuccess}
            disabled={required && !settings.require_2fa_admins && ownMissing}
            hint="Set up your own second factor first (your name at the top right, then Two-factor)."
          />
        </form>
      )}
      <UpdatesSection />
    </Panel>
  );
}
