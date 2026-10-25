import type { Resource, Zone } from "../api/client";
import type { View } from "../console/Header";
import { SHARED_ZONE } from "../topology/layout";
import { TYPE_LABEL } from "../topology/vocabulary";
import type { Command } from "./CommandPalette";
import type { AddPreset, ResourceIntents } from "./menus";
import { suggestRelation, RELATION_LABEL } from "./relations";
import { TEMPLATES } from "./templates";
import type { ResourceActions } from "./useResourceActions";
import { searchable } from "../topology/filters";

export interface CommandContext {
  resources: readonly Resource[];
  zones?: readonly Zone[];
  selected: Resource | undefined;
  actions: ResourceActions;
  intents: ResourceIntents & {
    add: (preset: AddPreset) => void;
    select: (id: string) => void;
    view: (view: View) => void;
    fit: (() => void) | null;
    settings: (tab?: string) => void;
    /** One's own account: two-factor sign-in, password, sessions. */
    account: (tab?: "Two-factor" | "Password" | "Sessions" | "Appearance") => void;
    exportConfiguration: () => void;
    help: () => void;
    /** Open the connect dialog for a chosen pair. */
    connectTo: (from: Resource, to: Resource) => void;
    editZone: (zone: string) => void;
    /** Open or close the assistant; null while AI is switched off (ADR 0026). */
    assistant: (() => void) | null;
  };
  settingsTabs: string[];
}

/** Everything the command palette offers, built from the same actions as the menus. */
export function buildCommands({ resources, zones = [], selected, actions, intents, settingsTabs }: CommandContext): Command[] {
  const commands: Command[] = [];
  if (selected) {
    const { handle, reason } = actions.managed(selected);
    commands.push({
      id: "sel-investigate",
      group: "Selected",
      label: `Investigate ${selected.name}`,
      hint: "I",
      run: () => { intents.investigate(selected); },
    }, {
      id: "sel-whatif",
      group: "Selected",
      label: `What if ${selected.name} fails?`,
      keywords: "impact blast radius depends rehearse simulate",
      run: () => { intents.whatIf(selected); },
    });
    // Shown also when it cannot be done, with the reason (as in the menus).
    const locked = reason ?? undefined;
    commands.push(
      { id: "sel-edit", group: "Selected", label: `Edit ${selected.name}`, hint: "E", disabled: locked, run: () => { intents.edit(selected); } },
      { id: "sel-delete", group: "Selected", label: `Delete ${selected.name}`, hint: "Del", keywords: "remove", disabled: locked, run: () => { actions.remove(selected); } },
    );
    if (handle?.kind === "manual") {
      commands.push(
        {
          id: "sel-connect",
          group: "Selected",
          label: `Connect ${selected.name} to…`,
          hint: "C",
          keywords: "link relation runs on member",
          run: () => { intents.connect(selected); },
        },
        {
          id: "sel-dependency",
          group: "Selected",
          label: `Add a dependency to ${selected.name}`,
          run: () => { intents.edit(selected, "dependency"); },
        },
      );
      // "Connect router to switch": one entry per other resource, shown while typing.
      for (const r of resources) {
        if (r.id === selected.id) continue;
        commands.push({
          id: `connect-${r.id}`,
          group: "Connect",
          label: `Connect ${selected.name} to ${r.name}`,
          hint: RELATION_LABEL[suggestRelation(selected.type, r.type)].label,
          keywords: `link ${r.zone ?? ""} ${TYPE_LABEL[r.type]}`,
          run: () => { intents.connectTo(selected, r); },
        });
      }
    } else {
      commands.push({
        id: "sel-connect",
        group: "Selected",
        label: `Connect ${selected.name} to…`,
        disabled: reason ?? "Connections start at a device or service declared by hand.",
        run: () => undefined,
      });
    }
    commands.push({ id: "sel-copy", group: "Selected", label: `Copy the name ${selected.name}`, run: () => { actions.copyName(selected); } });
    commands.push({ id: "sel-link", group: "Selected", label: `Copy the link to ${selected.name}`, run: () => { actions.copyLink(selected); } });
  }
  commands.push(
    { id: "add-website", group: "Actions", label: "Add website", hint: "N", keywords: "new url http probe", run: () => { intents.add({ kind: "website" }); } },
    { id: "add-device", group: "Actions", label: "Add device or service", keywords: "new router nas switch by hand manual", run: () => { intents.add({ kind: "device" }); } },
    ...TEMPLATES.map((t) => ({
      id: `template-${t.id}`,
      group: "Actions" as const,
      label: `Add from a template: ${t.title}`,
      keywords: "new several template vorlage",
      run: () => { intents.add({ kind: "template", template: t.id }); },
    })),
    { id: "add-describe", group: "Actions", label: "Describe your setup (AI proposal)", keywords: "ai assistant llm describe text proposal beschreiben ki", run: () => { intents.add({ kind: "describe" }); } },
    { id: "add-zone", group: "Actions", label: "New zone", keywords: "add site room rack place", run: () => { intents.add({ kind: "zone" }); } },
    { id: "add-server", group: "Actions", label: "Add server (agent)", keywords: "new host agent remote docker nat", run: () => { intents.settings("Servers"); } },
    { id: "add-docker", group: "Actions", label: "Add Docker host", keywords: "new containers socket proxy", run: () => { intents.add({ kind: "docker" }); } },
    { id: "import", group: "Actions", label: "Import configuration", keywords: "restore backup yaml", run: () => { intents.add({ kind: "import" }); } },
    { id: "export", group: "Actions", label: "Export configuration", keywords: "download backup yaml", run: intents.exportConfiguration },
    { id: "help", group: "Actions", label: "Keyboard shortcuts", hint: "?", keywords: "help keys", run: intents.help },
    { id: "account-2fa", group: "Account", label: "Two-factor sign-in (2FA): app, passkeys, recovery codes", keywords: "2fa mfa totp authenticator passkey security account", run: () => { intents.account("Two-factor"); } },
    { id: "account-password", group: "Account", label: "Change your password", keywords: "account password", run: () => { intents.account("Password"); } },
    { id: "account-sessions", group: "Account", label: "Your sessions (where you are signed in)", keywords: "account sessions devices sign out", run: () => { intents.account("Sessions"); } },
    { id: "account-theme", group: "Account", label: "Theme: Neon night, Miniature, Holo blueprint, Black and white", keywords: "appearance look colours colors dark light design farbe aussehen", run: () => { intents.account("Appearance"); } },
    { id: "view-city", group: "Views", label: "Show city (3D)", keywords: "stadt buildings districts", run: () => { intents.view("city"); } },
    { id: "view-3d", group: "Views", label: "Show topology (3D)", run: () => { intents.view("3d"); } },
    { id: "view-list", group: "Views", label: "Show list", run: () => { intents.view("list"); } },
    { id: "view-audit", group: "Views", label: "Show audit log", keywords: "history who", run: () => { intents.view("audit"); } },
  );
  if (intents.assistant) {
    commands.push({ id: "assistant", group: "Actions", label: "Ask the assistant", hint: "A", keywords: "ai chat question ki frage llm", run: intents.assistant });
  }
  if (intents.fit) {
    const fit = intents.fit;
    commands.push({ id: "fit", group: "Views", label: "Fit view", keywords: "camera zoom", run: fit });
  }
  for (const tab of settingsTabs) {
    commands.push({ id: `settings-${tab}`, group: "Settings", label: `Settings: ${tab}`, keywords: "preferences configure", run: () => { intents.settings(tab); } });
  }
  for (const z of zones) {
    commands.push({
      id: `zone-${z.name}`,
      group: "Zones",
      label: `Zone ${z.name}: rename or edit`,
      hint: `${String(z.resources)} resources`,
      keywords: "rename colour color delete move",
      run: () => { intents.editZone(z.name); },
    });
  }
  for (const r of resources) {
    commands.push({
      id: `resource-${r.id}`,
      group: "Resources",
      label: r.name,
      hint: `${TYPE_LABEL[r.type]} · ${r.zone ?? SHARED_ZONE}`,
      keywords: `${searchable(r).join(" ")} ${r.status}`,
      run: () => { intents.select(r.id); },
    });
  }
  return commands;
}
