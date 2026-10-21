import { useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { api, type ZoneConfig } from "../api/client";
import { errorText } from "../settings/save";
import { useToasts } from "./toast";

export interface ZoneActions {
  add: (zone: ZoneConfig) => Promise<void>;
  /** Change zone `name`; a new name follows it through the console's sources. */
  update: (name: string, zone: ZoneConfig) => Promise<void>;
  /** Delete an empty zone, or move what is in it to `moveTo` first. */
  remove: (name: string, moveTo?: string) => Promise<void>;
}

export function useZoneActions(): ZoneActions {
  const client = useQueryClient();
  const toasts = useToasts();
  return useMemo(() => {
    const settle = () => {
      for (const key of ["zones", "settings", "topology", "resource"]) {
        void client.invalidateQueries({ queryKey: [key] });
      }
      // Renames and moves reach the inventory with the next sync.
      setTimeout(() => {
        void client.invalidateQueries({ queryKey: ["topology"] });
        void client.invalidateQueries({ queryKey: ["zones"] });
      }, 1500);
    };
    const kept = (sources: string[]) =>
      sources.length ? `; ${sources.join(", ")} keep the old name (not changeable in the console)` : "";
    return {
      add: async (zone) => {
        await api.addZone(zone);
        toasts.show({
          message: `Zone ${zone.name} created`,
          tone: "success",
          action: { label: "Undo", run: () => api.deleteZone(zone.name).then(settle) },
        });
        settle();
      },
      update: async (name, zone) => {
        const change = await api.updateZone(name, zone);
        const renamed = zone.name !== name;
        toasts.show({
          message: renamed
            ? `Zone ${name} is now ${zone.name} (${String(change.moved)} changed)${kept(change.kept)}`
            : `Zone ${zone.name} saved`,
          tone: "success",
          action: renamed
            ? {
                label: "Undo",
                run: () => api.updateZone(zone.name, { ...zone, name }).then(settle),
              }
            : undefined,
        });
        settle();
      },
      remove: async (name, moveTo) => {
        const deleted = await api.deleteZone(name, moveTo);
        const zone = deleted.zone;
        toasts.show({
          message: moveTo
            ? `Zone ${name} deleted, ${String(deleted.moved)} moved to ${moveTo}${kept(deleted.kept)}`
            : `Zone ${name} deleted`,
          // Only a declaration without moves can be put back exactly: no resources and
          // no zones in it moved.
          action:
            zone && !deleted.moved && !deleted.children.length
              ? {
                  label: "Undo",
                  run: () =>
                    api.addZone(zone).then(settle, (error: unknown) => {
                      toasts.show({ message: errorText(error), tone: "error" });
                    }),
                }
              : undefined,
        });
        settle();
      },
    };
  }, [client, toasts]);
}
