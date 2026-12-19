import { useEffect, useState } from "react";

/**
 * Milliseconds elapsed since `startedAt`, re-rendering once per second while
 * it is set. Call it ONCE per page and share the value: the timer is cleared
 * as soon as `startedAt` becomes null, so a finished run leaves none behind.
 */
export function useElapsed(startedAt: number | null): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (startedAt === null) return;
    // Don't wait a full second for the first value after a new asset starts.
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [startedAt]);

  if (startedAt === null) return 0;
  return Math.max(0, now - startedAt);
}
