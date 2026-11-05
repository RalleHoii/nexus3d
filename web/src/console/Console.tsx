import { Suspense, useCallback, useEffect, useMemo, useState } from "react";

import { AccountDialog } from "../account/AccountDialog";
import type { AccountTab } from "../account/factors";
import { api, type Resource, type Status, type Topology, type Zone } from "../api/client";
import { useAiHidden, useDiagnosis, useIncident, useSources, useTopology, useWhatIf, useZones } from "../api/queries";
import { useEventStream } from "../api/stream";
import { ChatPanel } from "../chat/ChatPanel";
import { AddDialog } from "../manage/AddDialog";
import { buildCommands } from "../manage/commands";
import { CommandPalette } from "../manage/CommandPalette";
import { ConnectDialog } from "../manage/ConnectDialog";
import { EditResource } from "../manage/EditResource";
import { type AddPreset, resourceMenu, zoneMenu } from "../manage/menus";
import { defaultManualSource, dependencyOptions, zonesOf } from "../manage/options";
import { ShortcutHelp } from "../manage/ShortcutHelp";
import { useShortcuts } from "../manage/shortcuts";
import { useToasts } from "../manage/toast";
import { ToastProvider } from "../manage/Toasts";
import { findTarget, type Target, useResourceActions, type ViewChanges } from "../manage/useResourceActions";
import { isHandRelation } from "../manage/relations";
import { useZoneActions } from "../manage/useZoneActions";
import { ZoneDialog } from "../manage/ZoneDialog";
import { useCan } from "../auth/session";
import { errorText } from "../settings/save";
import { SettingsDialog } from "../settings/SettingsDialog";
import { tabsFor } from "../settings/tabs";
import type { MenuEntry } from "../ui/Menu";
import { useSettings } from "../settings/useSettings";
import { type Filters, isFiltering, matches, NO_FILTERS } from "../topology/filters";
import { NamesContext, namesOf } from "../topology/names";
import { SHARED_ZONE } from "../topology/layout";
import { supportsWebGL } from "../scene/webgl";
import { download } from "../ui/download";
import { Menu } from "../ui/Menu";
import { recall, remember } from "../ui/remember";
import { AuditLog } from "./AuditLog";
import { DetailPanel } from "./DetailPanel";
import { DiagnosisPanel } from "./DiagnosisPanel";
import { FilterBar } from "./FilterBar";
import { Header, type View } from "./Header";
import { GettingStarted } from "./GettingStarted";
import { IncidentList } from "./IncidentList";
import { linkFor, parseLink } from "./link";
import { IncidentPanel } from "./IncidentPanel";
import { InventoryTable } from "./InventoryTable";
import { ResourceList } from "./ResourceList";
import { SimulationBanner } from "./Simulation";
import { pageTitle, titleCounts } from "./title";
import { lazyChunk } from "../ui/chunks";
import { ChunkBoundary } from "../ui/ChunkBoundary";
import { WhatIfBanner } from "./WhatIf";
import { Timeline } from "./Timeline";

const TopologyScene = lazyChunk(() => import("../scene/TopologyScene"));
const CityScene = lazyChunk(() => import("../city/CityScene"));

const VIEWS: readonly View[] = ["city", "3d", "list"];

/** The view this browser used last; the city for a first visit (ADR 0018). */
function initialView(canRender3d: boolean): View {
  const kept = recall("view");
  // A phone starts with the list; the city is a tap away (product review).
  const phone = typeof window !== "undefined" && window.innerWidth < 768;
  const view = VIEWS.find((v) => v === kept) ?? (phone ? "list" : "city");
  return !canRender3d && (view === "city" || view === "3d") ? "list" : view;
}

const SEVERITY: Record<Status, number> = { down: 0, degraded: 1, unknown: 2, healthy: 3, none: 4 };

function byAttention(a: Resource, b: Resource): number {
  return SEVERITY[a.status] - SEVERITY[b.status] || a.name.localeCompare(b.name);
}

/** Return focus after closing a panel; fall back to the main region if the
 * element is gone (e.g. the incident resolved and left the list). */
function focusElement(selector: string) {
  const target = document.querySelector<HTMLElement>(selector) ?? document.querySelector("main");
  target?.focus();
}

type Selection = { kind: "resource" | "incident" | "diagnosis"; id: string } | null;

type OpenMenu =
  | { kind: "resource"; id: string; at: { x: number; y: number } }
  | { kind: "zone"; zone: string | null; at: { x: number; y: number } }
  | null;

/** Leave out what was just deleted, until a refresh no longer reports it. */
function withoutHidden(topology: Topology, hidden: ReadonlySet<string>): Topology {
  if (hidden.size === 0) return topology;
  return {
    ...topology,
    resources: topology.resources.filter((r) => !hidden.has(r.id)),
    relations: topology.relations.filter((r) => !hidden.has(r.from_id) && !hidden.has(r.to_id)),
  };
}

function EmptyInventory({ onAdd }: { onAdd: (preset: AddPreset) => void }) {
  const can = useCan();
  if (!can.change) {
    return (
      <div className="space-y-2">
        <p className="text-fg">Nothing to see here yet.</p>
        <p>Your area has no resources, or no zones are assigned to you yet. An administrator sets this under Users.</p>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <p className="text-fg">Nothing to watch yet.</p>
      <p>Add what Nexus3d should keep an eye on. It only reads, never changes anything.</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => { onAdd({ kind: "website" }); }} className="rounded-md bg-ember px-3 py-1.5 text-sm font-medium text-bg">
          + Website
        </button>
        <button type="button" onClick={() => { onAdd({ kind: "device" }); }} className="rounded-md border border-line-strong px-3 py-1.5 text-sm text-fg hover:border-ember">
          + Device or service
        </button>
        {can.admin ? (
          <button type="button" onClick={() => { onAdd({ kind: "import" }); }} className="mono-label px-2 py-1.5 text-muted hover:text-fg">
            Import a configuration
          </button>
        ) : null}
      </div>
    </div>
  );
}

/** While connecting: what to do next, and how to stop. */
function ConnectBanner({ from, onCancel }: { from: Resource; onCancel: () => void }) {
  return (
    <div role="status" className="flex items-center gap-3 border-b border-ember/40 bg-ember/10 px-4 py-2 text-sm">
      <span>
        Connect <strong className="font-medium">{from.name}</strong> to…: click the other resource in the list or
        the 3D view.
      </span>
      <button type="button" onClick={onCancel} className="mono-label ml-auto text-muted hover:text-fg">
        Cancel (Esc)
      </button>
    </div>
  );
}

const NO_ZONES: Zone[] = [];

/** Palette commands a role cannot use (the server refuses them anyway, ADR 0020). */
function allowedCommand(id: string, can: { change: boolean; admin: boolean }): boolean {
  if (!can.admin && (id === "add-docker" || id === "add-server" || id === "import" || id === "export")) return false;
  if (can.change) return true;
  return !(
    id.startsWith("add-") ||
    id.startsWith("template-") ||
    id.startsWith("connect-") ||
    id.startsWith("zone-") ||
    id === "sel-investigate"
  );
}

/** Investigations are started by operators and administrators. */
function withRole(entries: MenuEntry[], change: boolean): MenuEntry[] {
  if (change) return entries;
  return entries.map((e) => (e !== "separator" && e.id === "investigate" ? { ...e, disabled: true } : e));
}

export function Console() {
  return (
    <ToastProvider>
      <ConsoleView />
    </ToastProvider>
  );
}

function ConsoleView() {
  useEventStream();
  const query = useTopology();
  const sourcesQuery = useSources();
  const settings = useSettings().data;
  const toasts = useToasts();
  const can = useCan();
  // Back from linking single sign-on (ADR 0033): say how it went, once.
  useEffect(() => {
    const outcome = new URLSearchParams(window.location.search).get("sso");
    if (outcome === null) return;
    window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    const said: Record<string, string> = {
      linked: "Single sign-on is linked: it signs in this account from now on.",
      linked_elsewhere: "That identity is linked to another account already; nothing changed.",
    };
    toasts.show({ message: said[outcome] ?? "Single sign-on was not linked.", tone: outcome === "linked" ? "success" : "error" });
  }, [toasts]);
  const settingsTabs = tabsFor(can.role);
  const canRender3d = useMemo(() => supportsWebGL(), []);
  const [view, setViewState] = useState<View>(() => initialView(canRender3d));
  const setView = useCallback((next: View) => {
    setViewState(next);
    // The audit log is a visit, not a place to start from.
    if (next !== "audit") remember("view", next);
  }, []);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  // A link to a resource, incident or investigation opens it (product review).
  const [selection, setSelection] = useState<Selection>(() => parseLink(window.location.hash));
  // What if a resource fails (ADR 0028): it and everything that depends on it.
  const [whatIfId, setWhatIfId] = useState<string | null>(null);
  const [fitToken, setFitToken] = useState(0);
  const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set());
  const [pending, setPending] = useState<Target | null>(null);
  const [adding, setAdding] = useState<AddPreset | null>(null);
  const [menu, setMenu] = useState<OpenMenu>(null);
  const [palette, setPalette] = useState(false);
  const [help, setHelp] = useState(false);
  const [settingsTab, setSettingsTab] = useState<string | null>(null);
  const [accountTab, setAccountTab] = useState<AccountTab | null>(null);
  const [editing, setEditing] = useState<{ id: string; focus: "name" | "dependency" } | null>(null);
  const [investigate, setInvestigate] = useState<string | null>(null);
  /** Connecting: the start is chosen, the other end is picked next. */
  const [connecting, setConnecting] = useState<Resource | null>(null);
  const [linking, setLinking] = useState<{ from: Resource; to: Resource } | null>(null);
  /** The zone being edited; "" for a new one. */
  const [zoneEdit, setZoneEdit] = useState<string | null>(null);
  const zoneList = useZones().data ?? NO_ZONES;
  const zoneActions = useZoneActions();
  // The assistant on the right (ADR 0026): remembered per browser, gone when AI is off.
  const aiHidden = useAiHidden();
  const [chatOpen, setChatOpen] = useState(() => recall("assistant") === "open");
  const showChat = chatOpen && !aiHidden;
  const openChat = useCallback((open: boolean) => {
    setChatOpen(open);
    remember("assistant", open ? "open" : null);
  }, []);

  const raw = query.data;
  const topology = useMemo(() => (raw ? withoutHidden(raw, hidden) : undefined), [raw, hidden]);
  const resources = useMemo(() => topology?.resources ?? [], [topology]);
  // A tab in the background still tells that something is down (product review).
  const failing = titleCounts(resources);
  useEffect(() => {
    document.title = pageTitle(failing.down, failing.degraded);
    return () => {
      document.title = "Nexus3d";
    };
  }, [failing.down, failing.degraded]);
  // The address follows the selection, so it can be shared; a link opened selects.
  useEffect(() => {
    const next = linkFor(selection);
    if (window.location.hash !== next) {
      window.history.replaceState(null, "", next || `${window.location.pathname}${window.location.search}`);
    }
  }, [selection]);
  useEffect(() => {
    const opened = () => {
      const linked = parseLink(window.location.hash);
      if (linked) setSelection(linked);
    };
    window.addEventListener("hashchange", opened);
    return () => {
      window.removeEventListener("hashchange", opened);
    };
  }, []);
  const byId = useMemo(() => new Map(resources.map((r) => [r.id, r])), [resources]);
  const sourceById = useMemo(() => new Map((sourcesQuery.data ?? []).map((s) => [s.id, s])), [sourcesQuery.data]);
  const names = useMemo(
    () => namesOf(resources, topology?.relations ?? [], sourcesQuery.data ?? []),
    [resources, topology, sourcesQuery.data],
  );
  const visible = useMemo(
    () => resources.filter((r) => matches(r, filters, names.hostOf(r.id))).sort(byAttention),
    [resources, filters, names],
  );
  const visibleIds = useMemo(() => new Set(visible.map((r) => r.id)), [visible]);
  const presentTypes = useMemo(() => new Set(resources.map((r) => r.type)), [resources]);
  const counts = useMemo(() => {
    const c: Record<Status, number> = { healthy: 0, degraded: 0, down: 0, unknown: 0, none: 0 };
    for (const r of resources) c[r.status] += 1;
    return c;
  }, [resources]);

  // Forget hidden resources once a refresh no longer reports them.
  if (raw && hidden.size > 0) {
    const present = new Set(raw.resources.map((r) => r.id));
    const still = [...hidden].filter((id) => present.has(id));
    if (still.length !== hidden.size) setHidden(new Set(still));
  }
  // Select what was just added or renamed as soon as a refresh shows it.
  if (pending) {
    const found = findTarget(pending, resources, sourceById);
    if (found) {
      setPending(null);
      setSelection({ kind: "resource", id: found.id });
    }
  }
  // A resource that disappears on refresh drops the selection for good, so the
  // panel does not reopen by itself if it comes back later.
  if (selection?.kind === "resource" && topology && !byId.has(selection.id)) setSelection(null);
  // So does the what-if of a resource no longer shown.
  if (whatIfId !== null && topology && !byId.has(whatIfId)) setWhatIfId(null);
  const selectedResource =
    selection?.kind === "resource" && byId.has(selection.id) ? selection.id : null;
  const selectedIncident = selection?.kind === "incident" ? selection.id : null;
  const selectedRun = selection?.kind === "diagnosis" ? selection.id : null;
  const selected = selectedResource ? byId.get(selectedResource) : undefined;

  // A focused incident highlights its failing members and what depends on them;
  // a finished investigation highlights what it examined as affected and its causes.
  const incident = useIncident(selectedIncident);
  const run = useDiagnosis(selectedRun);
  const whatIf = useWhatIf(whatIfId);
  const focusIds = useMemo(() => {
    if (whatIfId !== null) {
      const found = whatIf.data?.resource_id === whatIfId ? whatIf.data : null;
      return new Set([whatIfId, ...(found?.affected.map((a) => a.id) ?? [])]);
    }
    const data = incident.data;
    if (data && data.id === selectedIncident) {
      return new Set([...data.members.map((m) => m.resource_id), ...data.impacted_ids]);
    }
    const report = run.data?.id === selectedRun ? run.data.report : null;
    if (report) {
      return new Set([
        ...report.affected_resource_ids,
        ...report.causes.map((c) => c.resource_id),
      ]);
    }
    return null;
  }, [whatIfId, whatIf.data, incident.data, selectedIncident, run.data, selectedRun]);

  const selectResource = useCallback((id: string) => {
    setSelection({ kind: "resource", id });
    setPending(null); // what the user picks wins over what was waiting to be shown
  }, []);
  /** A click on a resource: the other end while connecting, otherwise the selection. */
  const pick = (id: string) => {
    if (!connecting) {
      selectResource(id);
      return;
    }
    const to = byId.get(id);
    if (!to) return;
    if (to.id === connecting.id) {
      toasts.show({ message: "Pick another resource to connect to.", tone: "error" });
      return;
    }
    setLinking({ from: connecting, to });
    setConnecting(null);
  };
  // An incident or investigation opened brings its own highlight.
  const selectIncident = (id: string) => {
    setWhatIfId(null);
    setSelection({ kind: "incident", id });
  };
  const openRun = (id: string) => {
    setWhatIfId(null);
    setSelection({ kind: "diagnosis", id });
  };

  const changes = useMemo<ViewChanges>(
    () => ({
      hide: (id) => {
        setHidden((h) => new Set(h).add(id));
      },
      unhide: (id) => {
        setHidden((h) => {
          const next = new Set(h);
          next.delete(id);
          return next;
        });
      },
      select: selectResource,
      reveal: setPending,
    }),
    [selectResource],
  );
  const actions = useResourceActions({ sourceById, settings, readOnly: !can.change, admin: can.admin }, changes);

  const intents = useMemo(
    () => ({
      investigate: (r: Resource) => {
        if (!can.change) {
          toasts.show({ message: "Investigations are started by operators and administrators.", tone: "error" });
          return;
        }
        setSelection({ kind: "resource", id: r.id });
        setEditing(null); // the Investigate section is not shown while editing
        setInvestigate(r.id);
      },
      edit: (r: Resource, focus: "name" | "dependency" = "name") => {
        const { handle, reason } = actions.managed(r);
        if (!handle) {
          toasts.show({ message: reason, tone: "error" });
          return;
        }
        setSelection({ kind: "resource", id: r.id });
        setEditing({ id: r.id, focus });
      },
      connect: (r: Resource) => {
        const { handle, reason } = actions.managed(r);
        if (handle?.kind !== "manual") {
          toasts.show({
            message: reason ?? "Connections start at a device or service declared by hand. Connect from it to the website.",
            tone: "error",
          });
          return;
        }
        setMenu(null);
        setConnecting(r);
      },
      whatIf: (r: Resource) => {
        setSelection({ kind: "resource", id: r.id });
        setWhatIfId(r.id);
      },
    }),
    [actions, toasts, can.change],
  );
  // Escape stops connecting before it closes anything else.
  useEffect(() => {
    if (!connecting) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      // A menu or dialog opened meanwhile closes first.
      if (document.querySelector('[role="menu"], [aria-modal="true"]')) return;
      event.stopPropagation();
      setConnecting(null);
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
    };
  }, [connecting]);

  /** Delete, then keep the keyboard in the list: on the next row, from wherever the
   * delete came (list, details, menu, key). */
  const remove = (r: Resource) => {
    const at = visible.findIndex((x) => x.id === r.id);
    const next = visible[at + 1] ?? visible[at - 1];
    actions.remove(r);
    requestAnimationFrame(() => {
      if (document.querySelector('[aria-modal="true"]')) return; // a dialog keeps its focus
      focusElement(next ? `[data-resource-id="${CSS.escape(next.id)}"]` : "main");
    });
  };
  const removeAction = { ...actions, remove };

  const show3d = (view === "3d" || view === "city") && canRender3d;
  const Scene = view === "city" ? CityScene : TopologyScene;
  const shownView: View = view === "audit" ? "audit" : show3d ? view : "list";
  const fit = () => {
    setFitToken((n) => n + 1);
  };
  const investigateHandled = useCallback(() => {
    setInvestigate(null);
  }, []);
  const editedSource = editing && selected ? actions.managed(selected).handle?.source : undefined;
  const options = editedSource ? dependencyOptions(resources, sourceById, editedSource) : [];
  const zones = useMemo(
    () => [...new Set([...zonesOf(resources), ...zoneList.map((z) => z.name)])].sort(),
    [resources, zoneList],
  );
  const declaredZones = useMemo(
    () => zoneList.filter((z) => z.declared).map((z) => z.name),
    [zoneList],
  );
  const zoneColors = useMemo(
    () => new Map(zoneList.filter((z) => z.color).map((z) => [z.name, z.color ?? ""])),
    [zoneList],
  );

  /** E, Del and I act on the row with the keyboard focus, otherwise on the selection. */
  const target = (): Resource | undefined => {
    const row = document.activeElement?.closest('[aria-label="Resources"] li, [aria-label="Resources"] tr');
    const id = row?.querySelector("[data-resource-id]")?.getAttribute("data-resource-id");
    return (id ? byId.get(id) : undefined) ?? selected;
  };

  const step = (by: 1 | -1): boolean => {
    if (visible.length === 0) return false;
    const at = selectedResource ? visible.findIndex((r) => r.id === selectedResource) : -1;
    const next = visible[at === -1 ? (by === 1 ? 0 : visible.length - 1) : (at + by + visible.length) % visible.length];
    if (!next) return false;
    selectResource(next.id);
    focusElement(`[data-resource-id="${CSS.escape(next.id)}"]`);
    return true;
  };
  const showView = (next: View): boolean => {
    if ((next === "city" || next === "3d") && !canRender3d) return false;
    setView(next);
    return true;
  };

  useShortcuts({
    n: () => {
      if (!can.change) return false;
      setAdding({});
      return true;
    },
    e: () => {
      const r = target();
      if (!r) return false;
      intents.edit(r);
      return true;
    },
    delete: () => {
      const r = target();
      if (!r || editing) return false;
      remove(r);
      return true;
    },
    i: () => {
      const r = target();
      if (!r) return false;
      intents.investigate(r);
      return true;
    },
    c: () => {
      const r = target();
      if (!r) return false;
      intents.connect(r);
      return true;
    },
    "/": () => {
      const search = document.querySelector<HTMLInputElement>('input[aria-label="Search resources"]');
      if (!search) return false;
      search.focus();
      return true;
    },
    "?": () => {
      setHelp(true);
      return true;
    },
    "mod+k": () => {
      setMenu(null);
      setPalette(true);
      return true;
    },
    "mod+z": () => toasts.undo(),
    a: () => {
      if (aiHidden) return false;
      openChat(!chatOpen);
      return true;
    },
    // Through the resources as the list orders them, most urgent first.
    j: () => step(1),
    k: () => step(-1),
    f: () => {
      if (!show3d) return false;
      fit();
      return true;
    },
    "1": () => showView("city"),
    "2": () => showView("3d"),
    "3": () => showView("list"),
    "4": () => showView("audit"),
  });

  const menuResource = menu?.kind === "resource" ? byId.get(menu.id) : undefined;
  const built = menuResource ? resourceMenu(menuResource, removeAction, intents) : null;
  const openMenu = built ? { ...built, entries: withRole(built.entries, can.change) } : null;
  const closeMenu = useCallback(() => {
    setMenu(null);
  }, []);
  const filtering = isFiltering(filters);

  return (
    <NamesContext.Provider value={names}>
    <div className="flex h-svh flex-col">
      <Header
        view={shownView}
        onView={setView}
        canRender3d={canRender3d}
        onAdd={() => {
          setAdding({});
        }}
        onPalette={() => {
          setPalette(true);
        }}
        onAccount={() => {
          setAccountTab("Two-factor");
        }}
        onAlertSettings={
          can.admin
            ? () => {
                setSettingsTab("Alerts");
              }
            : null
        }
        onSettings={
          settingsTabs.length > 0
            ? () => {
                setSettingsTab("");
              }
            : null
        }
        assistant={
          aiHidden
            ? null
            : {
                open: showChat,
                toggle: () => {
                  openChat(!chatOpen);
                },
              }
        }
      />
      <SimulationBanner />
      {whatIfId !== null ? (
        <WhatIfBanner
          name={byId.get(whatIfId)?.name ?? whatIf.data?.name ?? "this resource"}
          whatIf={whatIf.data?.resource_id === whatIfId ? whatIf.data : undefined}
          failed={whatIf.isError}
          onClose={() => {
            setWhatIfId(null);
          }}
        />
      ) : null}
      {connecting ? (
        <ConnectBanner
          from={connecting}
          onCancel={() => {
            setConnecting(null);
          }}
        />
      ) : null}
      {!canRender3d && (
        <p role="status" className="border-b border-line bg-raised px-4 py-2 text-sm text-muted">
          3D topology unavailable: this browser has no WebGL. The list view shows the same data.
        </p>
      )}
      {topology?.truncated && (
        <p role="alert" className="border-b border-line bg-raised px-4 py-2 text-sm text-degraded">
          The inventory is larger than the display limit. Only the first{" "}
          {String(resources.length)} resources and the relations between them are shown.
        </p>
      )}
      <div className="flex min-h-0 flex-1">
      {/* A phone stacks the columns and scrolls; from md on they stand side by side. */}
      {view === "audit" ? (
        <main tabIndex={-1} className="flex min-h-0 min-w-0 flex-1 focus:outline-none">
          <AuditLog />
        </main>
      ) : (
        <main tabIndex={-1} className="flex min-h-0 min-w-0 flex-1 flex-col overflow-y-auto focus:outline-none md:flex-row md:overflow-visible">
          <section
            aria-label="Inventory"
            className={`flex shrink-0 flex-col border-b border-line md:border-b-0 md:border-r ${show3d ? "md:w-[320px]" : "min-w-0 md:flex-1 md:shrink"}`}
          >
            {can.admin ? (
              <GettingStarted
                sources={sourcesQuery.data ?? []}
                onAdd={() => {
                  setAdding({});
                }}
                onSettings={setSettingsTab}
              />
            ) : null}
            <IncidentList selectedId={selectedIncident} onSelect={selectIncident} />
            <FilterBar
              filters={filters}
              onChange={setFilters}
              presentTypes={presentTypes}
              counts={counts}
            />
            <p className="mono-label px-4 py-2 text-faint">
              {filtering
                ? `${String(visible.length)} of ${String(resources.length)} resources`
                : `${String(resources.length)} resources`}
            </p>
            <div className={`min-h-0 flex-1 ${show3d ? "max-h-[45vh] overflow-y-auto md:max-h-none" : "flex flex-col"}`}>
              {topology && !show3d ? (
                <InventoryTable
                  resources={visible}
                  sourceById={sourceById}
                  selectedId={selectedResource}
                  onSelect={pick}
                  onMenu={(id, at) => {
                    setMenu({ kind: "resource", id, at });
                  }}
                  actions={actions}
                  zones={zones}
                  empty={resources.length === 0 && !filtering ? <EmptyInventory onAdd={setAdding} /> : undefined}
                />
              ) : topology ? (
                <ResourceList
                  resources={visible}
                  relations={topology.relations}
                  selectedId={selectedResource}
                  onSelect={pick}
                  onMenu={(id, at) => {
                    setMenu({ kind: "resource", id, at });
                  }}
                  empty={resources.length === 0 && !filtering ? <EmptyInventory onAdd={setAdding} /> : undefined}
                />
              ) : (
                <p className="p-4 text-sm text-muted">
                  {query.isError ? "Could not load the topology." : "Loading topology…"}
                </p>
              )}
            </div>
          </section>
          <div className={`flex shrink-0 flex-col ${show3d ? "min-w-0 md:flex-1 md:shrink" : "md:w-[360px]"}`}>
            {show3d && (
              <section className="relative h-[60vh] min-h-0 md:h-auto md:flex-1" aria-label={view === "city" ? "City" : "Topology"}>
                {topology && (
                  <ChunkBoundary>
                  <Suspense fallback={<p className="p-4 text-sm text-muted">Loading 3D view…</p>}>
                    <Scene
                      topology={topology}
                      visibleIds={visibleIds}
                      selectedId={selectedResource}
                      onSelect={(id) => {
                        if (id !== null) pick(id);
                        else if (connecting) setConnecting(null);
                        else setSelection(null);
                      }}
                      canConnectFrom={(id) => {
                        const r = byId.get(id);
                        return r ? actions.managed(r).handle?.kind === "manual" : false;
                      }}
                      onConnectDrag={(fromId, toId) => {
                        const from = byId.get(fromId);
                        const to = byId.get(toId);
                        if (from && to && from.id !== to.id) setLinking({ from, to });
                      }}
                      zoneColors={zoneColors}
                      declaredZones={declaredZones}
                      onResourceMenu={(id, at) => {
                        setMenu({ kind: "resource", id, at });
                      }}
                      onZoneMenu={(zone, at) => {
                        // Resources without a zone are drawn in a pseudo zone: none to fill in.
                        setMenu({ kind: "zone", zone: zone === SHARED_ZONE ? null : zone, at });
                      }}
                      fitToken={fitToken}
                      focusIds={focusIds}
                    />
                  </Suspense>
                  </ChunkBoundary>
                )}
                {topology && resources.length === 0 && declaredZones.length === 0 && can.change ? (
                  <div className="pointer-events-none absolute inset-0 grid place-items-center">
                    <p className="pointer-events-auto rounded-lg border border-line bg-raised/90 px-4 py-3 text-sm text-muted">
                      Empty so far. Press <kbd className="font-mono text-fg">N</kbd> or right-click here to add something.
                    </p>
                  </div>
                ) : null}
                <button
                  type="button"
                  onClick={fit}
                  className="mono-label absolute bottom-4 right-4 rounded-md border border-line bg-raised px-3 py-1.5 text-muted hover:border-line-strong hover:text-fg"
                >
                  Fit view
                </button>
              </section>
            )}
            <Timeline
              onSelectResource={selectResource}
              onSelectIncident={selectIncident}
              className={show3d ? "h-44 shrink-0 border-t border-line [@media(max-height:500px)]:h-24" : "h-80 min-h-0 md:h-auto md:flex-1"}
            />
          </div>
          {selectedResource && selected && (
            <DetailPanel
              key={selectedResource}
              resourceId={selectedResource}
              byId={byId}
              onSelect={selectResource}
              onInvestigation={openRun}
              onClose={() => {
                setSelection(null);
                setEditing(null);
                focusElement(`[data-resource-id="${CSS.escape(selectedResource)}"]`);
              }}
              actions={(() => {
                const { handle, reason } = actions.managed(selected);
                return {
                  locked: reason,
                  edit: () => {
                    intents.edit(selected);
                  },
                  remove: () => {
                    remove(selected);
                  },
                  connect:
                    handle?.kind === "manual"
                      ? () => {
                          intents.connect(selected);
                        }
                      : null,
                  disconnect:
                    handle?.kind === "manual"
                      ? (rel) => {
                          const to = byId.get(rel.to_id);
                          if (to && isHandRelation(rel.type)) actions.disconnect(selected, to, rel.type);
                        }
                      : null,
                  openMenu: (at) => {
                    setMenu({ kind: "resource", id: selected.id, at });
                  },
                  editor:
                    editing?.id === selected.id && handle ? (
                      <EditResource
                        resource={selected}
                        handle={handle}
                        actions={actions}
                        options={options}
                        zones={zones}
                        focus={editing.focus}
                        onDone={() => {
                          setEditing(null);
                        }}
                      />
                    ) : null,
                  stopEditing: () => {
                    setEditing(null);
                  },
                  investigateRequested: investigate === selected.id,
                  investigateHandled,
                };
              })()}
            />
          )}
          {selectedIncident && (
            <IncidentPanel
              incidentId={selectedIncident}
              byId={byId}
              onSelectResource={selectResource}
              onInvestigation={openRun}
              onClose={() => {
                setSelection(null);
                focusElement(`[data-incident-id="${CSS.escape(selectedIncident)}"]`);
              }}
            />
          )}
          {selectedRun && (
            <DiagnosisPanel
              runId={selectedRun}
              byId={byId}
              onSelectResource={selectResource}
              onClose={() => {
                setSelection(null);
                focusElement("main");
              }}
            />
          )}
        </main>
      )}
      {showChat ? (
        <ChatPanel
          onClose={() => {
            openChat(false);
          }}
          onSelectResource={(id) => {
            if (view === "audit") setView(canRender3d ? "city" : "list");
            selectResource(id);
            // On a phone the panel covers the console: step aside to show the resource.
            if (window.matchMedia("(max-width: 767px)").matches) openChat(false);
          }}
          onSetup={
            can.admin
              ? () => {
                  setSettingsTab("AI");
                }
              : null
          }
        />
      ) : null}
      </div>

      {openMenu && menu ? (
        <Menu label={`Actions for ${menuResource?.name ?? ""}`} entries={openMenu.entries} note={openMenu.note} at={menu.at} onClose={closeMenu} />
      ) : null}
      {menu?.kind === "zone" ? (
        <Menu
          label={menu.zone ? `Zone ${menu.zone}` : "Topology"}
          entries={
            can.change
              ? zoneMenu(menu.zone, {
                  add: setAdding,
                  fit,
                  editZone: (zone) => {
                    setZoneEdit(zone);
                  },
                })
              : [{ id: "fit", label: "Fit view", onSelect: fit }]
          }
          at={menu.at}
          onClose={closeMenu}
        />
      ) : null}
      {adding && can.change ? (
        <AddDialog
          admin={can.admin}
          preset={adding}
          settings={settings}
          actions={actions}
          zoneActions={zoneActions}
          options={dependencyOptions(resources, sourceById, defaultManualSource(settings))}
          zones={zones}
          zoneList={zoneList}
          onClose={() => {
            setAdding(null);
          }}
        />
      ) : null}
      {palette ? (
        <CommandPalette
          commands={buildCommands({
            resources,
            zones: zoneList,
            selected,
            actions: removeAction,
            intents: {
              ...intents,
              add: setAdding,
              select: selectResource,
              view: setView,
              fit: show3d ? fit : null,
              settings: (tab) => {
                setSettingsTab(tab ?? "");
              },
              account: (tab) => {
                setAccountTab(tab ?? "Two-factor");
              },
              exportConfiguration: () => {
                api.exportSettings().then(
                  (text) => {
                    download(text, "nexus3d-config.yaml");
                  },
                  (error: unknown) => {
                    toasts.show({ message: errorText(error), tone: "error" });
                  },
                );
              },
              help: () => {
                setHelp(true);
              },
              connectTo: (from, to) => {
                setLinking({ from, to });
              },
              editZone: (zone) => {
                setZoneEdit(zone);
              },
              assistant: aiHidden
                ? null
                : () => {
                    openChat(true);
                  },
            },
            settingsTabs,
          }).filter((c) => allowedCommand(c.id, can) && !(aiHidden && c.id === "add-describe"))}
          onClose={() => {
            setPalette(false);
          }}
        />
      ) : null}
      {linking ? (
        <ConnectDialog
          from={linking.from}
          to={linking.to}
          onConnect={(type) => actions.connect(linking.from, linking.to, type)}
          onClose={() => {
            setLinking(null);
          }}
        />
      ) : null}
      {zoneEdit !== null ? (
        <ZoneDialog
          zone={zoneEdit ? (zoneList.find((z) => z.name === zoneEdit) ?? { name: zoneEdit, color: null, description: null, parent: null, declared: false, resources: 0, fixed: [] }) : null}
          zones={zoneList}
          actions={zoneActions}
          onClose={() => {
            setZoneEdit(null);
          }}
        />
      ) : null}
      {help ? (
        <ShortcutHelp
          onClose={() => {
            setHelp(false);
          }}
        />
      ) : null}
      {accountTab !== null ? (
        <AccountDialog
          initialTab={accountTab}
          onClose={() => {
            setAccountTab(null);
          }}
        />
      ) : null}
      {settingsTab !== null ? (
        <SettingsDialog
          initialTab={settingsTab || undefined}
          onClose={() => {
            setSettingsTab(null);
          }}
        />
      ) : null}
    </div>
    </NamesContext.Provider>
  );
}
