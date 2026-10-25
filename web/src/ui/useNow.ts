import { useEffect, useState } from "react";

/** The current time, renewed every `everyMs`: for texts like "down 12 min" that must
 * move on while the data stays the same. */
export function useNow(everyMs = 60_000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => {
      setNow(new Date());
    }, everyMs);
    return () => {
      window.clearInterval(timer);
    };
  }, [everyMs]);
  return now;
}
