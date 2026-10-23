import { useState } from "react";

import { api } from "../api/client";
import { Choice, Panel, type PanelProps, Pinned, Submit } from "./kit";
import { AssistantPanel } from "./panels";
import { useSave } from "./save";

/** Use AI in this console at all (ADR 0026). */
export function AiSwitch({ settings, submitLabel, onSaved }: PanelProps) {
  const [enabled, setEnabled] = useState(settings.ai.enabled);
  const save = useSave(api.setAi);
  return (
    <Panel
      title="AI in this console"
      intro="Everything works without AI. Switched off, the console shows no assistant, no AI option in investigations and no proposals from a description, and nothing is sent to an AI provider. The provider settings stay stored."
    >
      {settings.ai.pinned ? (
        <Pinned what="NEXUS3D_AI_ENABLED" />
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(enabled, { onSuccess: () => onSaved?.() });
          }}
        >
          <div className="space-y-2">
            <Choice
              name="ai"
              checked={enabled}
              onChange={() => {
                setEnabled(true);
              }}
              label="Use AI where I ask for it"
              hint="The assistant on the right, AI reports in investigations, proposals from a description."
            />
            <Choice
              name="ai"
              checked={!enabled}
              onChange={() => {
                setEnabled(false);
              }}
              label="No AI"
              hint="Hide everything AI for everyone; investigations stay rule-based."
            />
          </div>
          <Submit label={submitLabel} busy={save.isPending} error={save.error} saved={save.isSuccess} />
        </form>
      )}
    </Panel>
  );
}

/** Settings → AI: the switch, and the provider while AI is on. */
export function AiPanel(props: PanelProps) {
  return (
    <div className="space-y-10">
      <AiSwitch {...props} onSaved={undefined} />
      {props.settings.ai.enabled ? <AssistantPanel {...props} /> : null}
    </div>
  );
}
