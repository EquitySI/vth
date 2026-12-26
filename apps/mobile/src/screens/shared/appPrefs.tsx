import { createContext, useContext, useMemo, type ReactNode } from "react";
import { DEFAULT_PREFS, type AppPrefs, type AppPrefsState } from "../../design/contract/appPrefs";

// The preferences of this phone or tablet, for every screen of the app: `useAppPrefs()` reads them, changes some
// (`change({ density: "compact" })`) and puts some back (`reset("tabs")`). The app gives it the device's own
// (src/prefs/store.ts), a test fixed ones; without a provider they are the defaults and nothing changes.

const nothing: AppPrefsState = { prefs: DEFAULT_PREFS, change: () => undefined, reset: () => undefined };
const AppPrefsContext = createContext<AppPrefsState>(nothing);

export function AppPrefsProvider({ value, children }: { value: AppPrefsState; children: ReactNode }) {
  return <AppPrefsContext.Provider value={value}>{children}</AppPrefsContext.Provider>;
}

/** Preferences that do not change, for a state that is drawn: the defaults with `part` over them. */
export function FixedAppPrefs({ part, children }: { part?: Partial<AppPrefs> | undefined; children: ReactNode }) {
  const value = useMemo(() => ({ ...nothing, prefs: { ...DEFAULT_PREFS, ...part } }), [part]);
  return <AppPrefsContext.Provider value={value}>{children}</AppPrefsContext.Provider>;
}

export function useAppPrefs(): AppPrefsState {
  return useContext(AppPrefsContext);
}
