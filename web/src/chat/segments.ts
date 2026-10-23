import type { ChatMessage } from "../api/client";

export type Segment = { text: string } | { ref: string; id: string; name: string };

/** An answer as text and links: only references the answer lists (and the user can
 * still see) become links; everything else stays text, also what looks like markup. */
export function segments(message: Pick<ChatMessage, "text" | "resources">): Segment[] {
  const known = new Map(message.resources.map((r) => [r.ref, r]));
  const out: Segment[] = [];
  let rest = "";
  for (const part of message.text.split(/\b(R\d{1,5})\b/)) {
    const link = known.get(part);
    if (link) {
      if (rest) out.push({ text: rest });
      rest = "";
      out.push({ ref: link.ref, id: link.id, name: link.name });
    } else {
      rest += part;
    }
  }
  if (rest) out.push({ text: rest });
  return out;
}
