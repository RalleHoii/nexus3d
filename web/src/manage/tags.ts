/** Tags as typed: separated by commas or spaces; lowercase and unique like the server. */
export function parseTags(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(/[,\s]+/)) {
    const tag = raw.trim().toLowerCase();
    if (tag && !out.includes(tag)) out.push(tag);
  }
  return out;
}

export function tagsText(tags: readonly string[] | undefined): string {
  return (tags ?? []).join(", ");
}
