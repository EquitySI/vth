import { createContext, useContext, type ReactNode } from "react";
import { DEFAULT_TABS, type AppPrefsState } from "../../design/contract/appPrefs";

// The preferences of the web below 1 024 px, for every screen under its shell: `useAppPrefs()` reads them and changes some
// (`change({ theme: "dark" })`). The shell gives it this browser's own (lib/appPrefsStore.ts); without a provider they are
// the defaults and nothing changes.

const AppPrefsContext = createContext<AppPrefsState>({ prefs: { tabs: DEFAULT_TABS, theme: "auto" }, change: () => undefined });

export function AppPrefsProvider({ value, children }: { value: AppPrefsState; children: ReactNode }) {
  return <AppPrefsContext.Provider value={value}>{children}</AppPrefsContext.Provider>;
}

export function useAppPrefs(): AppPrefsState {
  return useContext(AppPrefsContext);
}
