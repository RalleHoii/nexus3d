/** Higher is better; null when the query does not match. */
export function score(text: string, query: string): number | null {
  const t = text.toLowerCase();
  const q = query.toLowerCase().trim();
  if (!q) return 0;
  if (t.startsWith(q)) return 100 - t.length / 1000;
  const at = t.indexOf(q);
  if (at >= 0) return (/[\s\-_./·(]/.test(t.charAt(at - 1)) ? 80 : 60) - at / 1000;
  let i = 0;
  for (const ch of t) if (ch === q[i]) i += 1;
  return i === q.length ? 20 - t.length / 1000 : null;
}
