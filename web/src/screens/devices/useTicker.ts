import { useEffect, useEffectEvent, useState } from "react";

/** The time as a clock the screen reads: it moves every `everyMs`, so a countdown counts down and an
 * "ago" grows. `now` is the clock, as an ISO time. */
export function useTicker(now: () => string, everyMs = 1000): Date {
  const [time, setTime] = useState(() => new Date(now()));
  const read = useEffectEvent(() => new Date(now()));
  useEffect(() => {
    const timer = setInterval(() => setTime(read()), everyMs);
    return () => clearInterval(timer);
  }, [everyMs]);
  return time;
}
