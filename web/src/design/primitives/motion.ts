import { useSyncExternalStore } from "react";

// Whether the person asked for less motion. A screen reads it here, never from the browser: the mock stream shows
// its output a line at a time instead of word by word when it is on.

const QUERY = "(prefers-reduced-motion: reduce)";

function subscribe(onChange: () => void): () => void {
  if (typeof matchMedia !== "function") {
    return () => undefined;
  }
  const list = matchMedia(QUERY);
  list.addEventListener("change", onChange);
  return () => list.removeEventListener("change", onChange);
}

const read = (): boolean => typeof matchMedia === "function" && matchMedia(QUERY).matches;

export function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribe, read, () => false);
}
