import type { TimelineEvent } from "../api/client";
import { STATUS_LABEL } from "../topology/vocabulary";

const KIND_LABEL: Record<TimelineEvent["kind"], string> = {
  status_changed: "Status changed",
  incident_opened: "Incident opened",
  incident_updated: "Incident updated",
  incident_resolved: "Incident resolved",
  incident_reopened: "Incident reopened",
  sync_failed: "Sync failed",
  sync_recovered: "Sync recovered",
  simulation_started: "Simulation started",
  simulation_stopped: "Simulation stopped",
};

export function describeEvent(event: TimelineEvent): string {
  if (event.kind === "status_changed" && event.from_status && event.to_status) {
    const from = STATUS_LABEL[event.from_status].toLowerCase();
    const to = STATUS_LABEL[event.to_status].toLowerCase();
    return `${event.resource_name ?? "Removed resource"}: ${from} → ${to}`;
  }
  return event.detail ? `${KIND_LABEL[event.kind]}: ${event.detail}` : KIND_LABEL[event.kind];
}
