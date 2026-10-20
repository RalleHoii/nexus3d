/** A titled block inside a side panel. */
export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-t border-line px-4 py-3">
      <h3 className="mono-label mb-2 text-faint">{title}</h3>
      {children}
    </section>
  );
}
