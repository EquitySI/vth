import { useMemo, useSyncExternalStore } from "react";
import { orderedTabs, type AppPrefsState, type PlaceId } from "../design/contract/appPrefs";
import { useThemePref } from "./theme";

// The preferences of the web below 1 024 px as this browser keeps them: the order of the places in localStorage "vt-app".
// The theme is not in there: it is the one the whole app has ("vt-theme", read by index.html before the script). A browser
// that blocks storage keeps a change until the page closes. Another tab's change is read here too.

const KEY = "vt-app";

function read(): string | null {
  try {
    return window.localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

function parsed(text: string | null): PlaceId[] {
  try {
    return orderedTabs((JSON.parse(text ?? "null") as { tabs?: unknown } | null)?.tabs);
  } catch {
    return orderedTabs(null);
  }
}

let text = read();
let current = parsed(text);
const listeners = new Set<() => void>();

/** The same list until something changed, so a render does not start another. */
function snapshot(): PlaceId[] {
  const now = read();
  if (now !== text) {
    text = now;
    current = parsed(now);
  }
  return current;
}

function save(tabs: readonly PlaceId[]): void {
  current = orderedTabs(tabs);
  try {
    window.localStorage.setItem(KEY, JSON.stringify({ tabs: current }));
    text = read();
  } catch {
    // Not kept: the order lasts until the page closes.
  }
  for (const listener of listeners) {
    listener();
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** This browser's own preferences, for the shell to hand to every screen under it. */
export function useDevicePrefs(): AppPrefsState {
  const tabs = useSyncExternalStore(subscribe, snapshot);
  const [theme, setTheme] = useThemePref();
  return useMemo(
    () => ({
      prefs: { tabs, theme },
      change: (part) => {
        if (part.theme !== undefined) {
          setTheme(part.theme);
        }
        if (part.tabs !== undefined) {
          save(part.tabs);
        }
      },
    }),
    // setTheme is new on every render and does the same.
    [tabs, theme],
  );
}
