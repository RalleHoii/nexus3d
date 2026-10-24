import type { Resource, Scenario, Source, WhatIf } from "../api/client";

/** Names listed in the banner; the rest is counted. */
const SHOWN = 6;

/** The names of what is affected, nearest first, a few at most. */
export function affectedText(whatIf: WhatIf): string {
  const names = [...whatIf.affected].sort((a, b) => a.distance - b.distance).map((a) => a.name);
  const listed = names.slice(0, SHOWN).join(", ");
  if (whatIf.truncated) return `${listed} and more`;
  return names.length > SHOWN ? `${listed} and ${String(names.length - SHOWN)} more` : listed;
}

export type Status = Scenario["steps"][number]["status"];

export interface StepDraft {
  key: number;
  at: string;
  resource: string;
  status: Status;
  detail: string;
}

export interface Draft {
  key: number;
  name: string;
  title: string;
  description: string;
  minutes: string;
  /** Seconds as stored; kept unless the minutes are changed (any 60 to 3600 is valid). */
  duration: number;
  steps: StepDraft[];
}

const NAME = /^[a-z0-9][a-z0-9-]{0,62}$/;
export const MAX_STEPS = 50;
export const MAX_SCENARIOS = 50;

let nextKey = 1;
export const key = () => nextKey++;

export function toDraft(s: Scenario): Draft {
  return {
    key: key(),
    name: s.name,
    title: s.title,
    description: s.description ?? "",
    minutes: minutesOf(s.duration),
    duration: s.duration,
    steps: s.steps.map((step) => ({
      key: key(),
      at: String(step.at),
      resource: step.resource,
      status: step.status,
      detail: step.detail ?? "",
    })),
  };
}

export function minutesOf(seconds: number): string {
  return String(Math.round(seconds / 60));
}

/** The scenario the server takes, or why not (checked again there). */
export function toScenario(d: Draft): Scenario | string {
  const label = d.title.trim() || d.name || "A scenario";
  if (!NAME.test(d.name)) return `${label}: the name takes lowercase letters, digits and dashes.`;
  if (!d.title.trim()) return `${d.name}: give it a title.`;
  const minutes = Number(d.minutes);
  const unchanged = d.minutes === minutesOf(d.duration);
  if (!unchanged && (d.minutes.trim() === "" || !Number.isInteger(minutes) || minutes < 1 || minutes > 60)) {
    return `${label}: the duration is 1 to 60 minutes.`;
  }
  if (d.steps.length === 0) return `${label}: add at least one step.`;
  const duration = unchanged ? d.duration : minutes * 60;
  const steps: Scenario["steps"] = [];
  for (const s of d.steps) {
    const at = Number(s.at);
    if (s.at.trim() === "" || !Number.isInteger(at) || at < 0 || at > duration) {
      return `${label}: every step is between 0 and ${String(duration)} seconds.`;
    }
    if (!s.resource) return `${label}: every step names a resource.`;
    steps.push({ at, resource: s.resource, status: s.status, detail: s.detail.trim() || null });
  }
  return {
    name: d.name,
    title: d.title.trim(),
    description: d.description.trim() || null,
    duration,
    steps: steps.sort((a, b) => a.at - b.at),
  };
}

/** `source/external id`, as scenarios name resources (ADR 0016). */
export function reference(r: Resource, sources: Map<string, Source>): string | null {
  const source = sources.get(r.source_id);
  return source ? `${source.name}/${r.external_id}` : null;
}

