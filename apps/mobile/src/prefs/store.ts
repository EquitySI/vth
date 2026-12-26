import { useEffect, useMemo, useSyncExternalStore } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { DEFAULT_PREFS, THEMES, restoredPrefs, type AppPrefs, type AppPrefsState } from "../design/contract/appPrefs";

// The preferences of this phone or tablet, in one entry of the device's key-value store. Nothing of it goes to a computer.
// A missing, older or damaged entry gives the defaults (`restoredPrefs`). Until the entry is read the defaults are drawn; a
// change made meanwhile is laid over what is read, never the other way round.

export const PREFS_STORAGE_KEY = "vt.app.v1";
/** Where the app kept the theme before it had this entry: read until a theme is in the entry. */
export const THEME_STORAGE_KEY = "vt.theme";

async function readKept(): Promise<Record<string, unknown>> {
  try {
    const kept: unknown = JSON.parse((await AsyncStorage.getItem(PREFS_STORAGE_KEY)) ?? "null");
    return typeof kept === "object" && kept !== null ? (kept as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

async function earlierTheme(): Promise<string | null> {
  const theme = await AsyncStorage.getItem(THEME_STORAGE_KEY).catch(() => null);
  return theme === "system" ? "auto" : theme;
}

export class PrefsStore {
  private current: AppPrefs = DEFAULT_PREFS;
  private reading: Promise<void> | null = null;
  private read = false;
  private early: Partial<AppPrefs> = {};
  private writing: Promise<void> = Promise.resolve();
  private readonly listeners = new Set<() => void>();

  /** The same object until something changed, so a render does not start another. */
  readonly snapshot = (): AppPrefs => this.current;

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /** Read the entry again; a call while it is being read waits for that one. */
  load(): Promise<void> {
    this.reading ??= this.readEntry().finally(() => {
      this.reading = null;
    });
    return this.reading;
  }

  private async readEntry(): Promise<void> {
    const kept = await readKept();
    const theme = THEMES.some((known) => known === kept["theme"]) ? kept["theme"] : await earlierTheme();
    const early = this.early;
    this.early = {};
    this.read = true;
    this.set({ ...restoredPrefs({ ...kept, theme }), ...early });
    if (Object.keys(early).length > 0) {
      this.write();
    }
  }

  readonly change = (part: Partial<AppPrefs>): void => {
    this.set(restoredPrefs({ ...this.current, ...part }));
    if (this.read && this.reading === null) {
      this.write();
      return;
    }
    this.early = { ...this.early, ...part };
    void this.load();
  };

  readonly reset = (...names: (keyof AppPrefs)[]): void => {
    const wanted = names.length > 0 ? names : (Object.keys(DEFAULT_PREFS) as (keyof AppPrefs)[]);
    this.change(Object.fromEntries(wanted.map((name) => [name, DEFAULT_PREFS[name]])));
  };

  private set(next: AppPrefs): void {
    if (JSON.stringify(next) === JSON.stringify(this.current)) {
      return;
    }
    this.current = next;
    for (const listener of this.listeners) {
      listener();
    }
  }

  // One write after the other: the last choice is the one that stays. One that fails lasts until the app closes.
  private write(): void {
    const entry = JSON.stringify(this.current);
    this.writing = this.writing.then(() => AsyncStorage.setItem(PREFS_STORAGE_KEY, entry)).catch(() => undefined);
  }
}

export const prefsStore = new PrefsStore();

/** The preferences this device keeps, read when the first screen is drawn. */
export function useDevicePrefs(store: PrefsStore = prefsStore): AppPrefsState {
  const prefs = useSyncExternalStore(store.subscribe, store.snapshot);
  useEffect(() => {
    void store.load();
  }, [store]);
  return useMemo(() => ({ prefs, change: store.change, reset: store.reset }), [prefs, store]);
}
