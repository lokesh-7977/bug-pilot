import { useEffect, useState } from "react";

/** Current time, refreshed every `every` ms. Pass null to stop the clock. */
export function useNow(every: number | null) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (every === null) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}
