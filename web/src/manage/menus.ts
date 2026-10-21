import type { Resource } from "../api/client";
import type { MenuEntry } from "../ui/Menu";
import type { ResourceActions } from "./useResourceActions";

export type AddKind = "website" | "device" | "docker" | "import";

export interface AddPreset {
  kind?: AddKind;
  zone?: string | null;
}

export interface ResourceIntents {
  investigate: (resource: Resource) => void;
  edit: (resource: Resource, focus?: "name" | "dependency") => void;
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
      { id: "edit", label: "Edit…", shortcut: "E", disabled: !handle, onSelect: () => { intents.edit(resource); } },
      {
        id: "dependency",
        label: "Add dependency…",
        disabled: !byHand,
        onSelect: () => { intents.edit(resource, "dependency"); },
      },
      { id: "duplicate", label: "Duplicate", disabled: !byHand, onSelect: () => { actions.duplicate(resource); } },
      "separator",
      { id: "copy", label: "Copy name", onSelect: () => { actions.copyName(resource); } },
      {
        id: "delete",
        label: "Delete",
        shortcut: "Del",
        danger: true,
        disabled: !handle,
        onSelect: () => { actions.remove(resource); },
      },
    ],
    note: reason ?? (handle.kind === "website" ? "Dependencies and copies are for devices and services declared by hand." : null),
  };
}

/** Right click on a zone or the empty floor of the 3D view. */
export function zoneMenu(
  zone: string | null,
  intents: { add: (preset: AddPreset) => void; fit: () => void },
): MenuEntry[] {
  return [
    {
      id: "device",
      label: zone ? `Add device or service in ${zone}…` : "Add device or service…",
      shortcut: "N",
      onSelect: () => { intents.add({ kind: "device", zone }); },
    },
    { id: "website", label: "Add website…", onSelect: () => { intents.add({ kind: "website" }); } },
    "separator",
    { id: "fit", label: "Fit view", onSelect: intents.fit },
  ];
}
