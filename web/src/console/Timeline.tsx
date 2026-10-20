import type { TimelineEvent } from "../api/client";
import { useEvents } from "../api/queries";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeOfDay } from "../ui/time";
import { describeEvent } from "./describeEvent";
import { SimBadge } from "./SimBadge";

export function TimelineList({ events, onSelectResource, onSelectIncident, timeZone }: {
  events: readonly TimelineEvent[];
  onSelectResource: (id: string) => void;
  /** Without it, incident events link to their resource (or nothing). */
  onSelectIncident?: (id: string) => void;
  timeZone?: string;
}) {
  if (events.length === 0) return <p className="px-4 py-2 text-sm text-muted">No events yet.</p>;
  return (
    <ol aria-label="Events" className="divide-y divide-line">
      {events.map((event) => {
        const { incident_id: incidentId, resource_id: resourceId } = event;
        const target =
          incidentId && onSelectIncident
            ? () => {
                onSelectIncident(incidentId);
              }
            : resourceId
              ? () => {
                  onSelectResource(resourceId);
                }
              : undefined;
        const content = (
          <>
            <time
              dateTime={event.at}
              title={localTime(event.at)}
              className="font-mono text-xs tabular-nums text-faint"
            >
              {timeOfDay(event.at, timeZone)}
            </time>
            <span className="flex h-4 items-center">
              {event.to_status ? (
                <StatusIcon status={event.to_status} />
              ) : (
                <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-faint" />
              )}
            </span>
            <span className="flex min-w-0 items-center gap-2">
              <span className="truncate">{describeEvent(event)}</span>
              {event.simulated && <SimBadge />}
            </span>
          </>
        );
        const className =
          "grid w-full grid-cols-[4.5rem_1rem_1fr] items-center gap-2 px-4 py-1.5 text-left text-sm";
        return (
          <li key={event.id}>
            {target ? (
              <button type="button" onClick={target} className={`${className} hover:bg-elev`}>
                {content}
              </button>
            ) : (
              <div className={className}>{content}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function Timeline({ onSelectResource, onSelectIncident, className = "" }: {
  onSelectResource: (id: string) => void;
  onSelectIncident: (id: string) => void;
  className?: string;
}) {
  const { data, isError } = useEvents();
  return (
    <section aria-label="Timeline" className={`flex min-h-0 flex-col bg-raised ${className}`}>
      <h2 className="mono-label border-b border-line px-4 py-2 text-faint">Timeline</h2>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {data ? (
          <TimelineList
            events={data.items}
            onSelectResource={onSelectResource}
            onSelectIncident={onSelectIncident}
          />
        ) : (
          <p className="px-4 py-2 text-sm text-muted">
            {isError ? "Could not load events." : "Loading…"}
          </p>
        )}
      </div>
    </section>
  );
}
