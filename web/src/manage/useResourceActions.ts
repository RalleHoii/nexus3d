import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";

import {
  api,
  type ConsoleSettings,
  type Endpoint,
  type ManualResource,
  type ManualSource,
  type ProbeSource,
  type Resource,
  type Source,
} from "../api/client";
import { errorText } from "../settings/save";
import { type Handle, type Managed, managedOf } from "./managed";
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
  addWebsite: (url: string, name: string) => Promise<void>;
  saveManual: (resource: Resource, handle: Handle, value: ManualResource) => Promise<void>;
  saveWebsite: (resource: Resource, handle: Handle, value: Endpoint) => Promise<void>;
  remove: (resource: Resource) => void;
  duplicate: (resource: Resource) => void;
  copyName: (resource: Resource) => void;
}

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
  { sourceById, settings }: {
    sourceById: ReadonlyMap<string, Source>;
    settings: ConsoleSettings | undefined;
  },
  view: ViewChanges,
): ResourceActions {
  const client = useQueryClient();
  const toasts = useToasts();

  const settle = useCallback(() => {
    const refresh = () => {
      for (const key of ["settings", "sources", "topology", "resource"]) {
        void client.invalidateQueries({ queryKey: [key] });
      }
    };
    refresh();
    for (const ms of SETTLE_MS) setTimeout(refresh, ms);
  }, [client]);

  return useMemo<ResourceActions>(() => {
    const sourceOf = (r: Resource) => sourceById.get(r.source_id);
    const managed = (r: Resource) => managedOf(r, sourceOf(r));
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

    return {
      managed,
      sourceOf,
      manualOf,
      websiteOf,
      remove,
      duplicate,
      copyName: (r) => {
        const clipboard = typeof navigator === "undefined" ? undefined : navigator.clipboard;
        if (!clipboard) {
          toasts.show({ message: "Copying is not available in this browser.", tone: "error" });
          return;
        }
        clipboard.writeText(r.name).then(
          () => {
            toasts.show({ message: `Copied “${r.name}”` });
          },
          () => {
            toasts.show({ message: "The browser did not allow copying.", tone: "error" });
          },
        );
      },
      addManual: async (resource) => {
        const result = await api.addManual(resource);
        view.reveal({ source: result.source, externalId: result.resource.name });
        toasts.show({ message: `Added ${result.resource.name}`, tone: "success" });
        settle();
      },
      addWebsite: async (url, name) => {
        const result = await api.addWebsite(url, name || undefined);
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
  }, [sourceById, settings, toasts, view, settle]);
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
