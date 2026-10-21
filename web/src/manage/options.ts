import type { ConsoleSettings, ManualSource, Resource, Source } from "../api/client";
import type { DependencyOption } from "./ResourceForm";

const INVENTORY = "inventory";

/** The source a new device goes to: the console's first one declared by hand. */
export function defaultManualSource(settings: ConsoleSettings | undefined): string {
  const shadowed = new Set(settings?.shadowed_sources ?? []);
  const own = settings?.sources.find((s): s is ManualSource => s.kind === "manual" && !shadowed.has(s.name));
  return own?.name ?? INVENTORY;
}

/**
 * What a resource of `local` may depend on: names in its own source, and
 * `<source>/<external id>` for everything else.
 */
export function dependencyOptions(
  resources: readonly Resource[],
  sourceById: ReadonlyMap<string, Source>,
  local: string,
): DependencyOption[] {
  const options: DependencyOption[] = [];
  for (const r of resources) {
    const source = sourceById.get(r.source_id);
    if (!source) continue;
    const ref = source.name === local && source.kind === "manual" ? r.external_id : `${source.name}/${r.external_id}`;
    options.push({ ref, label: source.name === local ? r.name : `${r.name} (${source.name})`, type: r.type });
  }
  return options.sort((a, b) => a.label.localeCompare(b.label));
}

export function zonesOf(resources: readonly Resource[]): string[] {
  return [...new Set(resources.map((r) => r.zone).filter((z): z is string => Boolean(z)))].sort();
}
