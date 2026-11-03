import type { Resource } from "../api/client";
import { useIncident } from "../api/queries";
import { STATUS_LABEL } from "../topology/vocabulary";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeAgo } from "../ui/time";
import { useEscape } from "../ui/useEscape";
import { Section } from "./Section";
import { InvestigateSection } from "./Investigate";
import { TimelineList } from "./Timeline";

export function IncidentPanel({ incidentId, byId, onSelectResource, onInvestigation, onClose }: {
  incidentId: string;
  byId: ReadonlyMap<string, Resource>;
  onSelectResource: (id: string) => void;
  onInvestigation: (runId: string) => void;
  onClose: () => void;
}) {
  const { data, isError } = useIncident(incidentId);
  useEscape(onClose);
  const observer = data?.cause === "observer";
  const failing = data?.members.filter((m) => m.status === "down" || m.status === "degraded") ?? [];
  const recovered = observer
    ? []
    : (data?.members.filter((m) => m.status !== "down" && m.status !== "degraded") ?? []);

  return (
    <aside
      aria-label="Incident details"
      className="fixed inset-0 z-30 flex flex-col overflow-y-auto bg-raised md:inset-auto md:bottom-0 md:right-0 md:top-12 md:w-[380px] md:border-l md:border-line md:shadow-[-20px_0_60px_-20px_rgb(0_0_0/0.6)] lg:static lg:z-auto lg:shrink-0 lg:shadow-none"
    >
      <div className="flex items-start justify-between gap-3 p-4">
        {data ? (
          <div className="min-w-0">
            <p className="mono-label text-faint">
              Incident · {data.state === "open" ? "open" : "resolved"}
            </p>
            <h2 className="mt-1 text-xl font-medium tracking-[-0.02em]">{data.title}</h2>
            <p className="mt-2 flex items-center gap-2 text-sm">
              <StatusIcon status={data.severity} />
              {STATUS_LABEL[data.severity]}
              <span className="text-muted">
                ·{" "}
                <time dateTime={data.opened_at} title={localTime(data.opened_at)}>
                  opened {timeAgo(data.opened_at)}
                </time>
                {data.resolved_at && (
                  <>
                    {" "}
                    · <time dateTime={data.resolved_at} title={localTime(data.resolved_at)}>
                      resolved {timeAgo(data.resolved_at)}
                    </time>
                  </>
                )}
              </span>
            </p>
            {observer && (
              <p className="mt-3 rounded border border-line-strong px-2 py-1.5 text-xs text-muted">
                The cause is Nexus3d itself: most checks and a local source failed at once, and
                its self-test found its own network cut off. What it could not check shows as
                unknown, not down.
              </p>
            )}
            {data.simulated && (
              <p className="mt-3 rounded border border-degraded/40 px-2 py-1.5 text-xs text-degraded">
                Simulated incident: produced by a fault simulation. No real infrastructure is
                affected.
              </p>
            )}
          </div>
        ) : (
          <p className="text-sm text-muted">{isError ? "Could not load incident." : "Loading…"}</p>
        )}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close incident"
          className="rounded p-1 text-muted hover:bg-elev hover:text-fg"
        >
          ✕
        </button>
      </div>

      {data && (
        <>
          <InvestigateSection kind="incident" targetId={data.id} onOpen={onInvestigation} />
          {observer ? (
            <Section title={`Could not be checked (${String(data.members.length)})`}>
              <ul className="space-y-1">
                {data.members.map((m) => (
                  <li key={m.resource_id} className="flex items-center gap-2 text-sm text-muted">
                    <StatusIcon status={m.status} />
                    {m.resource_name}
                  </li>
                ))}
              </ul>
            </Section>
          ) : (
            <Section title="Failing resources">
              <ul className="space-y-1">
                {failing.map((m) => (
                  <li key={m.resource_id} className="flex items-center gap-2 text-sm">
                    <StatusIcon status={m.status} />
                    <button
                      type="button"
                      disabled={!byId.has(m.resource_id)}
                      onClick={() => {
                        onSelectResource(m.resource_id);
                      }}
                      className="truncate hover:text-ember disabled:text-faint"
                    >
                      {m.resource_name}
                    </button>
                    {m.role === "suspected_origin" && (
                      <span className="mono-label text-ember">suspected origin</span>
                    )}
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-xs text-faint">
                The suspected origin is the failing resource that depends on no other failing
                resource. It comes from the topology alone and is not a diagnosis.
              </p>
            </Section>
          )}
          {recovered.length > 0 && (
            <Section title="No longer failing">
              <ul className="space-y-1">
                {recovered.map((m) => (
                  <li key={m.resource_id} className="flex items-center gap-2 text-sm text-muted">
                    <StatusIcon status={m.status} />
                    {m.resource_name}
                  </li>
                ))}
              </ul>
            </Section>
          )}
          {data.impacted_ids.length > 0 && (
            <Section title={`Possibly impacted (${String(data.impacted_ids.length)})`}>
              <p className="mb-2 text-xs text-faint">
                Not failing themselves, but they depend on a failing resource.
              </p>
              <ul className="flex flex-wrap gap-1.5">
                {data.impacted_ids.map((id) => {
                  const r = byId.get(id);
                  return r ? (
                    <li key={id}>
                      <button
                        type="button"
                        onClick={() => {
                          onSelectResource(id);
                        }}
                        className="flex items-center gap-1.5 rounded-full border border-line px-2 py-0.5 text-xs hover:border-line-strong"
                      >
                        <StatusIcon status={r.status} className="h-2.5 w-2.5" />
                        {r.name}
                      </button>
                    </li>
                  ) : null;
                })}
              </ul>
            </Section>
          )}
          <Section title="Events">
            <div className="-mx-4">
              <TimelineList events={[...data.events].reverse()} onSelectResource={onSelectResource} />
            </div>
          </Section>
        </>
      )}
    </aside>
  );
}
