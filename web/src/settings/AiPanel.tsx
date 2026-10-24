import { useId, useState } from "react";

import { api } from "../api/client";
import { Choice, Panel, type PanelProps, Pinned, Submit } from "./kit";
import { AssistantPanel } from "./panels";
import { inputClass, useSave } from "./save";

const MAX_NOTES = 2000;

/** The administrators' own instructions for the assistant (conventions, context). */
export function AssistantNotes({ settings }: PanelProps) {
  const [notes, setNotes] = useState(settings.ai.notes ?? "");
  const save = useSave(api.setAssistantNotes);
  const id = useId();
  return (
    <Panel
      title="Instructions for the assistant"
      intro="The assistant already knows what Nexus3d is, how the inventory is modelled and where things are in the console. Add what is particular to this installation: naming conventions, what matters most, how zones are meant. They apply to the chat and to proposals, after the built-in rules, which they cannot lift. Anyone who uses the assistant may see them in its answers: no secrets, and nothing people outside a zone should not know."
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(notes.trim() || null);
        }}
      >
        <label htmlFor={id} className="mono-label text-faint">
          Notes ({String(notes.length)} of {String(MAX_NOTES)})
        </label>
        <textarea
          id={id}
          className={`${inputClass} mt-1 min-h-32 font-mono`}
          value={notes}
          maxLength={MAX_NOTES}
          placeholder={"Host names follow site-role-number, e.g. zrh-nas-01.\nThe web shop matters most.\nZones are physical places, tags are roles."}
          onChange={(event) => {
            setNotes(event.target.value);
          }}
        />
        <Submit label="Save instructions" busy={save.isPending} error={save.error} saved={save.isSuccess} />
      </form>
    </Panel>
  );
}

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
      {props.settings.ai.enabled ? <AssistantNotes {...props} /> : null}
    </div>
  );
}
