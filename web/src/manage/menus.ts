import type { Resource } from "../api/client";
import type { MenuEntry } from "../ui/Menu";
import { discovered } from "./managed";
import type { ResourceActions } from "./useResourceActions";

export type AddKind = "website" | "device" | "template" | "describe" | "zone" | "docker" | "import";

export interface AddPreset {
  kind?: AddKind;
  zone?: string | null;
  /** A template to start with (its id). */
  template?: string;
}

export interface ResourceIntents {
  investigate: (resource: Resource) => void;
  edit: (resource: Resource, focus?: "name" | "dependency") => void;
  /** Pick the other end in the list or the 3D view. */
  connect: (resource: Resource) => void;
  /** Highlight what depends on it (ADR 0028); reads only. */
  whatIf: (resource: Resource) => void;
}

/** The actions for one resource, the same in every menu, the palette and the keys. */
export function resourceMenu(
  resource: Resource,
  actions: ResourceActions,
  intents: ResourceIntents,
): { entries: MenuEntry[]; note: string | null } {
  const { handle, reason } = actions.managed(resource);
  const byHand = handle?.kind === "manual";
  return {
    entries: [
      { id: "investigate", label: "Investigate", shortcut: "I", onSelect: () => { intents.investigate(resource); } },
      { id: "whatif", label: "What if this fails?", onSelect: () => { intents.whatIf(resource); } },
      { id: "edit", label: "Edit…", shortcut: "E", disabled: !handle, onSelect: () => { intents.edit(resource); } },
      { id: "connect", label: "Connect…", shortcut: "C", disabled: !byHand, onSelect: () => { intents.connect(resource); } },
      {
        id: "dependency",
        label: "Add dependency…",
        disabled: !byHand,
        onSelect: () => { intents.edit(resource, "dependency"); },
      },
      { id: "duplicate", label: "Duplicate", disabled: !byHand, onSelect: () => { actions.duplicate(resource); } },
      ...(discovered(resource)
        ? [
            {
              id: "exclude",
              label: "Exclude from discovery",
              disabled: !actions.canExclude(resource),
              onSelect: () => { actions.exclude(resource); },
            },
          ]
        : []),
      "separator",
      { id: "copy", label: "Copy name", onSelect: () => { actions.copyName(resource); } },
      { id: "copylink", label: "Copy link", onSelect: () => { actions.copyLink(resource); } },
      { id: "mute", label: "Mute alerts for an hour", disabled: !actions.canMute, onSelect: () => { actions.mute(resource); } },
      {
        id: "delete",
        label: "Delete",
        shortcut: "Del",
        danger: true,
        disabled: !handle,
        onSelect: () => { actions.remove(resource); },
      },
    ],
    note: reason ?? (handle.kind === "website" ? "Connections and copies start at devices and services declared by hand." : null),
  };
}

/** Right click on a zone or the empty floor of the 3D view. */
export function zoneMenu(
  zone: string | null,
  intents: { add: (preset: AddPreset) => void; fit: () => void; editZone: (zone: string) => void },
): MenuEntry[] {
  const entries: MenuEntry[] = [
    {
      id: "device",
      label: zone ? `Add device or service in ${zone}…` : "Add device or service…",
      shortcut: "N",
      onSelect: () => { intents.add({ kind: "device", zone }); },
    },
    {
      id: "template",
      label: zone ? `Add from a template in ${zone}…` : "Add from a template…",
      onSelect: () => { intents.add({ kind: "template", zone }); },
    },
    { id: "website", label: "Add website…", onSelect: () => { intents.add({ kind: "website" }); } },
  ];
  if (zone) {
    entries.push(
      "separator",
      { id: "rename-zone", label: `Rename or edit zone ${zone}…`, onSelect: () => { intents.editZone(zone); } },
      { id: "sub-zone", label: `New zone inside ${zone}…`, onSelect: () => { intents.add({ kind: "zone", zone }); } },
    );
  } else {
    entries.push({ id: "zone", label: "New zone…", onSelect: () => { intents.add({ kind: "zone" }); } });
  }
  entries.push("separator", { id: "fit", label: "Fit view", onSelect: intents.fit });
  return entries;
}
