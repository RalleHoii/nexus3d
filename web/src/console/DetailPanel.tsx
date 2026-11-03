import { type ReactNode, useEffect, useRef } from "react";

import type { Relation, Resource } from "../api/client";
import { useChecks, useLoad, useResource, useSources } from "../api/queries";
import { loadParts } from "../city/load";
import { SHARED_ZONE } from "../topology/layout";
import { RELATION_VERB, STATUS_LABEL, TYPE_LABEL } from "../topology/vocabulary";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeAgo } from "../ui/time";
import { useEscape } from "../ui/useEscape";
import { useNow } from "../ui/useNow";
import { HistorySection } from "./HistorySection";
import { failingSinceText } from "./historyText";
import { InvestigateSection } from "./Investigate";
import { Section } from "./Section";
import { SimBadge } from "./SimBadge";
import { useNames } from "../topology/names";

/** The other end of a relation into a zone the user does not see (ADR 0020). */
const OUTSIDE = "00000000-0000-0000-0000-000000000000";

function RelationList({ relations, direction, byId, onSelect, onRemove }: {
  relations: readonly Relation[];
  direction: "out" | "in";
  byId: ReadonlyMap<string, Resource>;
  onSelect: (id: string) => void;
  /** Relations declared by hand from this resource can be removed. */
  onRemove?: (relation: Relation) => void;
}) {
  return (
    <ul className="space-y-1">
      {relations.map((rel) => {
        const otherId = direction === "out" ? rel.to_id : rel.from_id;
        const other = byId.get(otherId);
        return (
          <li key={rel.id} className="flex items-center gap-2 text-sm">
            <span className="w-36 shrink-0 text-muted">{RELATION_VERB[rel.type][direction]}</span>
            {other ? (
              <button
                type="button"
                onClick={() => {
                  onSelect(other.id);
                }}
                className="flex min-w-0 items-center gap-1.5 hover:text-ember"
              >
                <StatusIcon status={other.status} />
                <span className="truncate">{other.name}</span>
              </button>
            ) : otherId === OUTSIDE ? (
              <span className="text-faint" title="This resource is in a zone you do not see.">
                outside your area
              </span>
            ) : (
              <span className="text-faint">unknown resource</span>
            )}
            {onRemove && other && rel.origin === "declared" ? (
              <button
                type="button"
                aria-label={`Remove: ${RELATION_VERB[rel.type].out} ${other.name}`}
                onClick={() => {
                  onRemove(rel);
                }}
                className="ml-auto text-faint hover:text-down"
              >
                ✕
              </button>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

/** What the console can do with the resource shown (M7c). */
export interface DetailActions {
  /** null when it can be changed; otherwise why not. */
  locked: string | null;
  edit: () => void;
  remove: () => void;
  /** Only for resources declared by hand: start a connection from it. */
  connect: (() => void) | null;
  /** Remove a relation declared by hand from it. */
  disconnect: ((relation: Relation) => void) | null;
  openMenu: (at: { x: number; y: number }) => void;
  /** The edit form while editing, shown instead of the details. */
  editor: ReactNode;
  stopEditing: () => void;
  /** "Investigate" was chosen from a menu, the palette or the I key. */
  investigateRequested: boolean;
  investigateHandled: () => void;
}

const TOOL =
  "mono-label rounded-md border border-line px-2 py-1 text-muted hover:border-line-strong hover:text-fg";

/** The last checks Nexus3d ran (websites, DNS, certificates, checks by hand): when,
 * how long, and why they failed; a second try is marked. */
function LastChecks({ resourceId }: { resourceId: string }) {
  const checks = useChecks(resourceId).data ?? [];
  if (checks.length === 0) return null;
  return (
    <Section title="Last checks">
      <ul aria-label="Last checks" className="space-y-1.5">
        {checks.map((c) => (
          <li key={`${c.at}-${c.signal}`} className="text-sm">
            <div className="flex items-center gap-2">
              <StatusIcon status={c.status} />
              <time className="mono-label normal-case text-faint" dateTime={c.at} title={localTime(c.at)}>
                {timeAgo(c.at)}
              </time>
              <span className="font-mono text-xs text-muted">{c.signal}</span>
              <span className="text-xs text-faint">{c.milliseconds} ms</span>
              {c.retried ? <span className="mono-label text-faint">2nd try</span> : null}
            </div>
            {c.detail ? <p className="pl-5 text-xs text-muted">{c.detail}</p> : null}
          </li>
        ))}
      </ul>
    </Section>
  );
}

export function DetailPanel({ resourceId, byId, onSelect, onInvestigation, onClose, actions }: {
  resourceId: string;
  byId: ReadonlyMap<string, Resource>;
  onSelect: (id: string) => void;
  onInvestigation: (runId: string) => void;
  onClose: () => void;
  actions?: DetailActions;
}) {
  const now = useNow();
  const names = useNames();
  const { data, isError } = useResource(resourceId);
  const load = useLoad().data?.find((l) => l.resource_id === resourceId);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusHeading = useRef(false);
  const loaded = data?.id === resourceId;
  const sources = useSources().data;
  const parts = data?.parts ?? [];
  const sourceName = (id: string) => sources?.find((s) => s.id === id)?.name ?? "a source";
  const partSource = (partId: string) => {
    const part = parts.find((p) => p.id === partId);
    return part ? sourceName(part.source_id) : "another source";
  };

  useEscape(actions?.editor ? actions.stopEditing : onClose);

  // Following a relation link replaces the clicked button; move focus to the new
  // heading instead of losing it.
  useEffect(() => {
    if (loaded && focusHeading.current) {
      focusHeading.current = false;
      heading.current?.focus();
    }
  }, [loaded, resourceId]);

  // Back from editing: the keyboard continues at the panel's heading.
  const editing = Boolean(actions?.editor);
  const wasEditing = useRef(editing);
  useEffect(() => {
    if (wasEditing.current && !editing) heading.current?.focus();
    wasEditing.current = editing;
  }, [editing]);

  const follow = (id: string) => {
    focusHeading.current = true;
    onSelect(id);
  };

  return (
    <aside
      aria-label="Resource details"
      className="fixed inset-0 z-30 flex flex-col overflow-y-auto bg-raised md:inset-auto md:bottom-0 md:right-0 md:top-12 md:w-[380px] md:border-l md:border-line md:shadow-[-20px_0_60px_-20px_rgb(0_0_0/0.6)] lg:static lg:z-auto lg:shrink-0 lg:shadow-none"
    >
      <div className="flex items-start justify-between gap-3 p-4">
        {data ? (
          <div className="min-w-0">
            <p className="mono-label text-faint [overflow-wrap:anywhere]">
              {TYPE_LABEL[data.type]} · {data.zone ?? SHARED_ZONE}
              {names.hostOf(data.id) ? <> · on {names.hostOf(data.id)}</> : null}
            </p>
            <h2
              ref={heading}
              tabIndex={-1}
              title={data.name}
              className="mt-1 truncate text-xl font-medium tracking-[-0.02em] focus:outline-none"
            >
              {data.name}
            </h2>
            <p className="mt-2 flex items-center gap-2 text-sm">
              <StatusIcon status={data.status} />
              {STATUS_LABEL[data.status]}
              {data.unconfirmed ? (
                <span
                  className="mono-label rounded border border-line px-1.5 py-0.5 text-muted"
                  title="A check failed, but not often enough in a row yet: no incident, no alert."
                >
                  unconfirmed
                </span>
              ) : null}
              {data.failing_since && (data.status === "down" || data.status === "degraded") ? (
                <span className="text-muted" title={localTime(data.failing_since)}>
                  {failingSinceText(data.failing_since, now)}
                </span>
              ) : null}
              {data.stale && (
                <span className="mono-label rounded border border-line px-1.5 py-0.5 text-unknown">
                  stale data
                </span>
              )}
              {data.flapping && (
                <span className="mono-label rounded border border-degraded/40 px-1.5 py-0.5 text-degraded">
                  flapping · 5+ changes in 30 min
                </span>
              )}
            </p>
            {data.tags?.length ? (
              <ul aria-label="Tags" className="mt-2 flex flex-wrap gap-1">
                {data.tags.map((t) => (
                  <li key={t} className="mono-label rounded border border-line px-1.5 text-muted">
                    {t}
                  </li>
                ))}
              </ul>
            ) : null}
            {actions && !actions.editor ? (
              <div role="toolbar" aria-label="Resource actions" className="mt-3 flex flex-wrap items-center gap-1.5">
                {actions.locked ? null : (
                  <>
                    <button type="button" onClick={actions.edit} className={TOOL}>
                      Edit
                    </button>
                    {actions.connect ? (
                      <button type="button" onClick={actions.connect} className={TOOL}>
                        Connect
                      </button>
                    ) : null}
                    <button type="button" onClick={actions.remove} className={`${TOOL} hover:text-down`}>
                      Delete
                    </button>
                  </>
                )}
                <button
                  type="button"
                  aria-label="More actions"
                  aria-haspopup="menu"
                  onClick={(event) => {
                    const rect = event.currentTarget.getBoundingClientRect();
                    actions.openMenu({ x: rect.left, y: rect.bottom + 4 });
                  }}
                  className={TOOL}
                >
                  ⋯
                </button>
                {actions.locked ? <p className="w-full pt-1 text-xs text-faint">{actions.locked}</p> : null}
              </div>
            ) : null}
          </div>
        ) : (
          <p className="text-sm text-muted">{isError ? "Could not load resource." : "Loading…"}</p>
        )}
        <button
          type="button"
          onClick={onClose}
          aria-label="Close details"
          className="rounded p-1 text-muted hover:bg-elev hover:text-fg"
        >
          ✕
        </button>
      </div>

      {data && actions?.editor ? <div className="border-t border-line p-4">{actions.editor}</div> : null}
      {data && !actions?.editor && (
        <>
          <InvestigateSection
            kind="resource"
            targetId={data.id}
            onOpen={onInvestigation}
            startRequested={actions?.investigateRequested}
            onStartHandled={actions?.investigateHandled}
          />
          <Section title="Signals">
            {data.signals.length === 0 ? (
              <p className="text-sm text-muted">
                No signals reported. Status is unknown until a source reports one.
              </p>
            ) : (
              <ul className="space-y-2">
                {data.signals.map((s) => (
                  <li key={`${s.part_id ?? ""}:${s.signal}`} className="text-sm">
                    <div className="flex items-center gap-2">
                      <StatusIcon status={s.status} />
                      <span className="font-mono">{s.signal}</span>
                      <span className="text-muted">{STATUS_LABEL[s.status]}</span>
                      {s.part_id ? (
                        <span className="mono-label normal-case text-faint" title="Read from the Docker host on it: a failure there makes it degraded, not down.">
                          via {partSource(s.part_id)}
                        </span>
                      ) : null}
                      {s.simulated && <SimBadge />}
                      {s.stale && (
                        <span className="mono-label text-unknown">
                          stale · last reported {STATUS_LABEL[s.reported_status].toLowerCase()}
                        </span>
                      )}
                    </div>
                    {s.detail && <p className="mt-0.5 pl-5 text-muted">{s.detail}</p>}
                    <p className="mono-label mt-0.5 pl-5 normal-case text-faint">
                      <time dateTime={s.observed_at} title={localTime(s.observed_at)}>
                        observed {timeAgo(s.observed_at)}
                      </time>
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <LastChecks resourceId={data.id} />

          <HistorySection resourceId={data.id} />

          {load && loadParts(load).length > 0 ? (
            <Section title="Load">
              <p className="text-sm" title="CPU as cores in use of the host's cores; memory of the container's limit, or of the host's memory without one (as docker stats shows it).">
                {loadParts(load).join(" · ")}
              </p>
              <p className="mono-label mt-0.5 normal-case text-faint">
                <time dateTime={load.at} title={localTime(load.at)}>
                  measured {timeAgo(load.at)}
                </time>
              </p>
            </Section>
          ) : null}

          {(data.relations_out.length > 0 || data.relations_in.length > 0) && (
            <Section title="Relations">
              <div className="space-y-2">
                <RelationList
                  relations={data.relations_out}
                  direction="out"
                  byId={byId}
                  onSelect={follow}
                  onRemove={actions?.disconnect ?? undefined}
                />
                <RelationList
                  relations={data.relations_in}
                  direction="in"
                  byId={byId}
                  onSelect={follow}
                />
              </div>
            </Section>
          )}

          {Object.keys(data.attributes).length > 0 && (
            <Section title="Attributes">
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
                {Object.entries(data.attributes).map(([key, value]) => (
                  <div key={key} className="contents">
                    <dt className="font-mono text-faint">{key}</dt>
                    <dd className="truncate font-mono">{String(value)}</dd>
                  </div>
                ))}
              </dl>
            </Section>
          )}

          <Section title="Identity">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 font-mono text-xs">
              <dt className="text-faint">id</dt>
              <dd className="truncate">{data.id}</dd>
              <dt className="text-faint">external</dt>
              <dd className="truncate">{data.external_id}</dd>
            </dl>
            {parts.length > 0 ? (
              <>
                <p className="mt-3 text-xs text-faint">
                  One resource, read by {String(parts.length + 1)} sources: what it is comes from the
                  first, the others add their signals and details.
                </p>
                <ul aria-label="Sources" className="mt-1 space-y-0.5 font-mono text-xs">
                  <li>
                    {sourceName(data.source_id)} <span className="text-faint">· {data.external_id}</span>
                  </li>
                  {parts.map((p) => (
                    <li key={p.id}>
                      {sourceName(p.source_id)} <span className="text-faint">· {p.external_id} ({p.name})</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
          </Section>
        </>
      )}
    </aside>
  );
}
