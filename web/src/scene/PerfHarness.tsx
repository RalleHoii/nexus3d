import { useEffect, useMemo, useState } from "react";

import { syntheticTopology } from "../topology/synthetic";
import TopologyScene from "./TopologyScene";

/**
 * Dev-only performance harness: `/?perf=300` renders a synthetic topology and
 * reports the average frame rate over 5 s (see ADR 0008).
 */
export function PerfHarness({ count }: { count: number }) {
  const topology = useMemo(() => syntheticTopology(count), [count]);
  const visibleIds = useMemo(() => new Set(topology.resources.map((r) => r.id)), [topology]);
  const [fps, setFps] = useState<number | null>(null);

  useEffect(() => {
    let frames = 0;
    let handle = 0;
    let start = 0;
    const tick = (t: number) => {
      if (start === 0) start = t + 1000; // ignore the first second (warm-up)
      if (t >= start) frames += 1;
      if (t - start >= 5000) {
        const value = Math.round((frames * 1000) / (t - start));
        setFps(value);
        Object.assign(window, { __nexus3dPerf: { fps: value, count } });
        return;
      }
      handle = requestAnimationFrame(tick);
    };
    handle = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(handle);
    };
  }, [count]);

  return (
    <div className="relative h-svh">
      <TopologyScene
        topology={topology}
        visibleIds={visibleIds}
        selectedId={null}
        onSelect={() => undefined}
        frameloop="always"
      />
      <p className="mono-label absolute left-4 top-4 rounded bg-bg/80 px-2 py-1 text-fg">
        {count} resources · {fps === null ? "measuring…" : `${String(fps)} fps`}
      </p>
    </div>
  );
}
