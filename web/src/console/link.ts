/** Links into the console (product review): `#/resource/<id>`, `#/incident/<id>`,
 * `#/investigation/<id>`. Only ids of the expected form are taken; what they point at
 * is still loaded, and checked, by the server like any selection. */
export type Linked = { kind: "resource" | "incident" | "diagnosis"; id: string };

const ID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const PATH = new RegExp(`^#/(resource|incident|investigation)/(${ID})$`, "i");
const KIND = { resource: "resource", incident: "incident", investigation: "diagnosis" } as const;
const SEGMENT = { resource: "resource", incident: "incident", diagnosis: "investigation" } as const;

export function parseLink(hash: string): Linked | null {
  const match = PATH.exec(hash);
  if (!match) return null;
  const segment = (match[1] ?? "").toLowerCase() as keyof typeof KIND;
  return { kind: KIND[segment], id: (match[2] ?? "").toLowerCase() };
}

export function linkFor(selection: Linked | null): string {
  return selection ? `#/${SEGMENT[selection.kind]}/${selection.id}` : "";
}

/** The whole address of a selection, to copy and share. */
export function absoluteLink(selection: Linked, location: Pick<Location, "origin" | "pathname"> = window.location): string {
  return `${location.origin}${location.pathname}${linkFor(selection)}`;
}
