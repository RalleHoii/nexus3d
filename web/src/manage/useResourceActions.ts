import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";

import {
  api,
  type BatchItem,
  type ConsoleSettings,
  type Endpoint,
  type ManualResource,
  type ManualSource,
  type ProbeSource,
  type Resource,
  type Source,
} from "../api/client";
import { absoluteLink } from "../console/link";
import { errorText } from "../settings/save";
import { discovered, type Handle, locked, type Managed, managedOf, READ_ONLY } from "./managed";
import { type HandRelation, RELATION_LABEL, targetOf } from "./relations";
import { useToasts } from "./toast";

/** A resource by source and external id: what is known before it has an id. */
export interface Target {
  source: string;
  externalId: string;
}

export interface ResourceActions {
  managed: (resource: Resource) => Managed;
  sourceOf: (resource: Resource) => Source | undefined;
  manualOf: (handle: Handle) => ManualResource | undefined;
  websiteOf: (handle: Handle) => Endpoint | undefined;
  addManual: (resource: ManualResource) => Promise<void>;
  addWebsite: (url: string, name: string, expectStatus?: Endpoint["expect_status"]) => Promise<void>;
  saveManual: (resource: Resource, handle: Handle, value: ManualResource) => Promise<void>;
  saveWebsite: (resource: Resource, handle: Handle, value: Endpoint) => Promise<void>;
  remove: (resource: Resource) => void;
  duplicate: (resource: Resource) => void;
  copyName: (resource: Resource) => void;
  /** The address of its details, to share. */
  copyLink: (resource: Resource) => void;
  /** Operators and administrators hold its alert messages for an hour (maintenance). */
  canMute: boolean;
  mute: (resource: Resource) => void;
  /** Whether this person may hide a discovered device (administrators). */
  canExclude: (resource: Resource) => boolean;
  /** Hide a discovered device for good (ADR 0027). */
  exclude: (resource: Resource) => void;
  /** Store a relation with `from` (declared by hand) to any resource. */
  connect: (from: Resource, to: Resource, type: HandRelation) => Promise<void>;
  disconnect: (from: Resource, to: Resource, type: HandRelation) => void;
  /** Several new resources as one change (templates). */
  addMany: (resources: ManualResource[]) => Promise<void>;
  /** One change on many resources, with Undo. Resolves when it is done. */
  bulk: (resources: readonly Resource[], change: BulkChange) => Promise<void>;
}

export type BulkChange =
  | { action: "zone"; zone: string | null }
  | { action: "tag" | "untag"; tag: string }
  | { action: "delete" };

/** What the actions change in the views right away, before the next sync shows it. */
export interface ViewChanges {
  hide: (id: string) => void;
  unhide: (id: string) => void;
  select: (id: string) => void;
  /** Select the resource as soon as a refresh shows it. */
  reveal: (target: Target) => void;
}

// Changes apply in the background (ADR 0015): the sync shows them a moment later.
const SETTLE_MS = [1500, 4000, 9000];

function siteTarget(source: string, name: string): Target {
  return { source, externalId: `site:${name}` };
}

export function useResourceActions(
  { sourceById, settings, readOnly = false, admin = false }: {
    sourceById: ReadonlyMap<string, Source>;
    settings: ConsoleSettings | undefined;
    /** A viewer: nothing can be changed (ADR 0020). */
    readOnly?: boolean;
    /** An administrator: may also exclude discovered devices. */
    admin?: boolean;
  },
  view: ViewChanges,
): ResourceActions {
  const client = useQueryClient();
  const toasts = useToasts();
  const copy = useCallback((text: string, done: string) => {
    const clipboard = typeof navigator === "undefined" ? undefined : navigator.clipboard;
    if (!clipboard) {
      toasts.show({ message: "Copying is not available in this browser.", tone: "error" });
      return;
    }
    clipboard.writeText(text).then(
      () => {
        toasts.show({ message: done });
      },
      () => {
        toasts.show({ message: "The browser did not allow copying.", tone: "error" });
      },
    );
  }, [toasts]);

  const settle = useCallback(() => {
    const refresh = () => {
      for (const key of ["settings", "sources", "topology", "resource", "zones", "servers"]) {
        void client.invalidateQueries({ queryKey: [key] });
      }
    };
    refresh();
    for (const ms of SETTLE_MS) setTimeout(refresh, ms);
  }, [client]);

  return useMemo<ResourceActions>(() => {
    const sourceOf = (r: Resource) => sourceById.get(r.source_id);
    const managed = (r: Resource) => (readOnly ? locked(READ_ONLY) : managedOf(r, sourceOf(r)));
    const manualOf = (h: Handle) =>
      settings?.sources
        .find((s): s is ManualSource => s.kind === "manual" && s.name === h.source)
        ?.resources?.find((r) => r.name === h.name);
    const websiteOf = (h: Handle) =>
      settings?.sources
        .find((s): s is ProbeSource => s.kind === "probe" && s.name === h.source)
        ?.endpoints.find((e) => e.name === h.name);
    const failed = (error: unknown) => {
      toasts.show({ message: errorText(error), tone: "error" });
    };
    const muted = () => {
      for (const key of ["silences", "alerts", "audit"]) void client.invalidateQueries({ queryKey: [key] });
    };

    const remove = (r: Resource) => {
      const { handle, reason } = managed(r);
      if (!handle) {
        toasts.show({ message: reason, tone: "error" });
        return;
      }
      // Gone at once, with Undo at once; Undo waits for the deletion if it still runs.
      view.hide(r.id);
      const counted = (n: number) => {
        if (n) toasts.update(toast, { message: `Deleted ${r.name} and ${String(n)} ${n === 1 ? "dependency" : "dependencies"} on it` });
      };
      // Resolves to the restore, which tells which of its own dependencies are gone since.
      const deleting: Promise<() => Promise<string[]>> =
        handle.kind === "manual"
          ? api.deleteManual(handle.source, handle.name).then((deleted) => {
              counted(deleted.dependents?.length ?? 0);
              return () => api.restoreManual(deleted).then((restored) => restored.dropped ?? []);
            })
          : api.deleteWebsite(handle.source, handle.name).then((deleted) => {
              counted(deleted.dependents?.length ?? 0);
              return () => api.restoreWebsite(deleted).then(() => []);
            });
      const toast = toasts.show({
        message: `Deleted ${r.name}`,
        action: {
          label: "Undo",
          run: () =>
            deleting.then(
              (restore) =>
                restore().then((dropped) => {
                  view.unhide(r.id);
                  view.select(r.id);
                  toasts.show({
                    message: dropped.length
                      ? `Restored ${r.name}, without its dependency on ${dropped.join(", ")}: deleted in the meantime`
                      : `Restored ${r.name}`,
                    tone: "success",
                  });
                  settle();
                }),
              () => undefined, // the deletion failed: nothing to undo (reported below)
            ),
        },
      });
      deleting.then(settle, (error: unknown) => {
        toasts.dismiss(toast);
        view.unhide(r.id);
        failed(error);
      });
    };

    const duplicate = (r: Resource) => {
      const { handle } = managed(r);
      const original = handle?.kind === "manual" ? manualOf(handle) : undefined;
      if (!handle || !original) {
        toasts.show({ message: "Only resources declared by hand can be duplicated.", tone: "error" });
        return;
      }
      const taken = new Set(
        settings?.sources.find((s): s is ManualSource => s.kind === "manual" && s.name === handle.source)?.resources?.map((x) => x.name),
      );
      let name = `${original.name}-copy`;
      for (let n = 2; taken.has(name); n += 1) name = `${original.name}-copy-${String(n)}`;
      api.addManual({ ...original, name }, handle.source).then(
        () => {
          view.reveal({ source: handle.source, externalId: name });
          toasts.show({
            message: `Duplicated as ${name}`,
            action: { label: "Undo", run: () => api.deleteManual(handle.source, name).then(settle) },
          });
          settle();
        },
        failed,
      );
    };

    const relationText = (from: Resource, to: Resource, type: HandRelation) =>
      `${from.name} ${RELATION_LABEL[type].label.toLowerCase()} ${to.name}`;

    const connect = async (from: Resource, to: Resource, type: HandRelation) => {
      const { handle, reason } = managed(from);
      if (handle?.kind !== "manual") {
        throw new Error(reason ?? "Only resources declared by hand can start a connection.");
      }
      const target = targetOf(to, sourceById);
      if (!target) throw new Error("The other resource's source is not known yet.");
      const change = { source: handle.source, name: handle.name, type, ...target };
      const result = await api.addRelation(change);
      const undo = async () => {
        await api.removeRelation(change);
        // runs_on replaced what it ran on before: put that back too.
        if (result.replaced) {
          const [src, id] = result.replaced.includes("/")
            ? [result.replaced.slice(0, result.replaced.indexOf("/")), result.replaced.slice(result.replaced.indexOf("/") + 1)]
            : [handle.source, result.replaced];
          await api.addRelation({ source: handle.source, name: handle.name, type, to_source: src, to_id: id });
        }
        settle();
      };
      toasts.show({
        message: `Connected: ${relationText(from, to, type)}${result.replaced ? ` (instead of ${result.replaced})` : ""}`,
        tone: "success",
        action: { label: "Undo", run: undo },
      });
      settle();
    };

    const disconnect = (from: Resource, to: Resource, type: HandRelation) => {
      const { handle } = managed(from);
      const target = targetOf(to, sourceById);
      if (handle?.kind !== "manual" || !target) {
        toasts.show({ message: "Only relations declared by hand can be removed here.", tone: "error" });
        return;
      }
      const change = { source: handle.source, name: handle.name, type, ...target };
      api.removeRelation(change).then(
        (removed) => {
          toasts.show({
            message: `Removed: ${relationText(from, to, type)}`,
            action: {
              label: "Undo",
              run: () => api.addRelation({ ...change, position: removed.position }).then(settle),
            },
          });
          settle();
        },
        failed,
      );
    };

    const bulk = async (rs: readonly Resource[], change: BulkChange) => {
      const items: BatchItem[] = [];
      const ids: string[] = [];
      for (const r of rs) {
        const { handle } = managed(r);
        if (!handle) continue;
        items.push({ kind: handle.kind, source: handle.source, name: handle.name });
        ids.push(r.id);
      }
      const locked = rs.length - items.length;
      if (!items.length) {
        toasts.show({ message: "None of these can be changed in the console.", tone: "error" });
        return;
      }
      if (change.action === "delete") for (const id of ids) view.hide(id);
      let result;
      try {
        result = await api.batch({ items, ...change });
      } catch (error) {
        if (change.action === "delete") for (const id of ids) view.unhide(id);
        throw error;
      }
      const done = {
        zone: change.action === "zone" ? `Moved ${String(result.changed)} to ${change.zone ?? "their source's zone"}` : "",
        tag: change.action === "tag" ? `Tagged ${String(result.changed)} “${change.tag}”` : "",
        untag: change.action === "untag" ? `Removed the tag “${change.tag}” from ${String(result.changed)}` : "",
        delete: `Deleted ${String(result.changed)}`,
      }[change.action];
      const undo = result.undo;
      toasts.show({
        message: locked ? `${done}; ${String(locked)} not changeable here, left as they are` : done,
        tone: "success",
        action: {
          label: "Undo",
          run: () =>
            api.undoBatch(undo).then((back) => {
              if (change.action === "delete") for (const id of ids) view.unhide(id);
              toasts.show({
                message: back.skipped.length
                  ? `Undone, except ${back.skipped.join(", ")}: changed in the meantime`
                  : "Undone",
              });
              settle();
            }),
        },
      });
      settle();
    };

    return {
      managed,
      sourceOf,
      connect,
      disconnect,
      bulk,
      addMany: async (resources) => {
        const result = await api.addManualMany(resources);
        const first = result.resources[0];
        if (first) view.reveal({ source: result.source, externalId: first.name });
        toasts.show({
          message: `Added ${String(result.resources.length)}: ${result.resources.map((r) => r.name).join(", ")}`,
          tone: "success",
          action: {
            label: "Undo",
            run: () =>
              api
                .batch({
                  action: "delete",
                  items: result.resources.map((r) => ({ kind: "manual", source: result.source, name: r.name })),
                })
                .then(settle),
          },
        });
        settle();
      },
      manualOf,
      websiteOf,
      remove,
      duplicate,
      canMute: !readOnly,
      mute: (r) => {
        api.addSilence({ resource_id: r.id, minutes: 60, reason: "Muted from the console" }).then(
          (silence) => {
            toasts.show({
              message: `Alerts about ${r.name} are muted for an hour; they still show under the bell.`,
              action: { label: "Undo", run: () => api.endSilence(silence.id).then(muted, failed) },
            });
            muted();
          },
          failed,
        );
      },
      canExclude: (r) => admin && discovered(r),
      exclude: (r) => {
        view.hide(r.id);
        api.excludeDevice(r.id).then(
          () => {
            toasts.show({ message: `Excluded ${r.name} from discovery. Settings → Servers can include it again.` });
            settle();
          },
          (error: unknown) => {
            view.unhide(r.id);
            failed(error);
          },
        );
      },
      copyName: (r) => {
        copy(r.name, `Copied “${r.name}”`);
      },
      copyLink: (r) => {
        copy(absoluteLink({ kind: "resource", id: r.id }), `Copied the link to “${r.name}”`);
      },
      addManual: async (resource) => {
        const result = await api.addManual(resource);
        view.reveal({ source: result.source, externalId: result.resource.name });
        toasts.show({ message: `Added ${result.resource.name}`, tone: "success" });
        settle();
      },
      addWebsite: async (url, name, expectStatus) => {
        const result = await api.addWebsite(url, name || undefined, expectStatus);
        view.reveal(siteTarget(result.source, result.endpoint.name));
        toasts.show({ message: `Added ${result.endpoint.name}: first check in a moment`, tone: "success" });
        settle();
      },
      saveManual: async (r, handle, value) => {
        const result = await api.updateManual(handle.source, handle.name, value);
        // The stored name (normalised by the server) is the resource's id in its source:
        // a rename makes a new resource.
        const saved = result.resource.name;
        if (saved !== handle.name) {
          view.hide(r.id);
          view.reveal({ source: result.source, externalId: saved });
        }
        toasts.show({ message: `Saved ${saved}`, tone: "success" });
        settle();
      },
      saveWebsite: async (r, handle, value) => {
        const result = await api.updateWebsite(handle.source, handle.name, value);
        const saved = result.endpoint.name;
        if (saved !== handle.name) {
          view.hide(r.id);
          view.reveal(siteTarget(result.source, saved));
        }
        toasts.show({ message: `Saved ${saved}`, tone: "success" });
        settle();
      },
    };
  }, [sourceById, settings, readOnly, admin, toasts, view, settle, copy, client]);
}

/** Resolve a `Target` once the topology contains it. */
export function findTarget(
  target: Target,
  resources: readonly Resource[],
  sourceById: ReadonlyMap<string, Source>,
): Resource | undefined {
  return resources.find(
    (r) => r.external_id === target.externalId && sourceById.get(r.source_id)?.name === target.source,
  );
}
