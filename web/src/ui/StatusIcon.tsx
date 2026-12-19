import type { Status } from "../api/client";
import { STATUS_LABEL } from "../topology/vocabulary";

const COLOR: Record<Status, string> = {
  healthy: "text-healthy",
  degraded: "text-degraded",
  down: "text-down",
  unknown: "text-unknown",
  none: "text-faint",
  misconfigured: "text-faint",
};

/**
 * Status is never colour alone (ADR 0007): each status has its own shape.
 * healthy = filled circle, degraded = triangle, down = cross in a square,
 * unknown = dashed hollow circle, none (a network: no status by nature) = a short dash,
 * misconfigured (its check is not run: the target is refused) = a circle struck through.
 */
export function StatusIcon({ status, className = "" }: { status: Status; className?: string }) {
  return (
    <svg
      viewBox="0 0 12 12"
      role="img"
      aria-label={STATUS_LABEL[status]}
      className={`h-3 w-3 shrink-0 ${COLOR[status]} ${className}`}
    >
      {status === "healthy" && <circle cx="6" cy="6" r="4.5" fill="currentColor" />}
      {status === "degraded" && <path d="M6 1.2 11 10.5H1Z" fill="currentColor" />}
      {status === "down" && (
        <>
          <rect x="1" y="1" width="10" height="10" rx="1.5" fill="currentColor" />
          <path d="M3.8 3.8 8.2 8.2M8.2 3.8 3.8 8.2" stroke="var(--bg)" strokeWidth="1.6" />
        </>
      )}
      {status === "none" && <path d="M3 6h6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />}
      {status === "misconfigured" && (
        <>
          <circle cx="6" cy="6" r="4.2" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M3.1 8.9 8.9 3.1" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </>
      )}
      {status === "unknown" && (
        <circle
          cx="6"
          cy="6"
          r="4.2"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeDasharray="2 1.6"
        />
      )}
    </svg>
  );
}
