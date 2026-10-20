import { useEffect, useRef } from "react";

import type { Relation, Resource } from "../api/client";
import { useResource } from "../api/queries";
import { SHARED_ZONE } from "../topology/layout";
import { RELATION_VERB, STATUS_LABEL, TYPE_LABEL } from "../topology/vocabulary";
import { StatusIcon } from "../ui/StatusIcon";
import { localTime, timeAgo } from "../ui/time";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-line px-4 py-3">
      <h3 className="mono-label mb-2 text-faint">{title}</h3>
      {children}
    </section>
  );
}

function RelationList({ relations, direction, byId, onSelect }: {
  relations: readonly Relation[];
  direction: "out" | "in";
  byId: ReadonlyMap<string, Resource>;
  onSelect: (id: string) => void;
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
            ) : (
              <span className="text-faint">unknown resource</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function DetailPanel({ resourceId, byId, onSelect, onClose }: {
  resourceId: string;
  byId: ReadonlyMap<string, Resource>;
  onSelect: (id: string) => void;
  onClose: () => void;
}) {
  const { data, isError } = useResource(resourceId);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusHeading = useRef(false);
  const loaded = data?.id === resourceId;

  // Escape closes the panel from anywhere except text inputs.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.target instanceof HTMLInputElement) return;
      onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  // Following a relation link replaces the clicked button; move focus to the new
  // heading instead of losing it.
  useEffect(() => {
    if (loaded && focusHeading.current) {
      focusHeading.current = false;
      heading.current?.focus();
    }
  }, [loaded, resourceId]);

  const follow = (id: string) => {
    focusHeading.current = true;
    onSelect(id);
  };

  return (
    <aside
      aria-label="Resource details"
      className="flex w-[380px] shrink-0 flex-col overflow-y-auto border-l border-line bg-raised"
    >
      <div className="flex items-start justify-between gap-3 p-4">
        {data ? (
          <div className="min-w-0">
            <p className="mono-label text-faint">
              {TYPE_LABEL[data.type]} · {data.zone ?? SHARED_ZONE}
            </p>
            <h2
              ref={heading}
              tabIndex={-1}
              className="mt-1 truncate text-xl font-medium tracking-[-0.02em] focus:outline-none"
            >
              {data.name}
            </h2>
            <p className="mt-2 flex items-center gap-2 text-sm">
              <StatusIcon status={data.status} />
              {STATUS_LABEL[data.status]}
              {data.stale && (
                <span className="mono-label rounded border border-line px-1.5 py-0.5 text-unknown">
                  stale data
                </span>
              )}
            </p>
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

      {data && (
        <>
          <Section title="Signals">
            {data.signals.length === 0 ? (
              <p className="text-sm text-muted">
                No signals reported. Status is unknown until a source reports one.
              </p>
            ) : (
              <ul className="space-y-2">
                {data.signals.map((s) => (
                  <li key={s.signal} className="text-sm">
                    <div className="flex items-center gap-2">
                      <StatusIcon status={s.status} />
                      <span className="font-mono">{s.signal}</span>
                      <span className="text-muted">{STATUS_LABEL[s.status]}</span>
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

          {(data.relations_out.length > 0 || data.relations_in.length > 0) && (
            <Section title="Relations">
              <div className="space-y-2">
                <RelationList
                  relations={data.relations_out}
                  direction="out"
                  byId={byId}
                  onSelect={follow}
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
          </Section>
        </>
      )}
    </aside>
  );
}
