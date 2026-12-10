import { createContext, useContext, type ReactNode } from "react";

// The time the screens measure "ago" and countdowns against. The gallery fixes it at design.json's
// "now"; the prototype lets it run from there.

const NowContext = createContext<Date>(new Date(0));

export function NowProvider({ now, children }: { now: Date; children: ReactNode }) {
  return <NowContext.Provider value={now}>{children}</NowContext.Provider>;
}

export function useNow(): Date {
  return useContext(NowContext);
}
