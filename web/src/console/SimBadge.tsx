/** Marks anything produced while a fault simulation was active. */
export function SimBadge() {
  return (
    <span
      title="Simulated: produced by a fault simulation, not by real infrastructure"
      className="mono-label rounded border border-degraded/50 px-1 py-px text-[0.6rem] text-degraded"
    >
      sim
    </span>
  );
}
