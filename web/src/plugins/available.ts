import { useSyncExternalStore } from "react";
import { isDesktop } from "../api/desktop";
import { breakpoint } from "../design/tokens/tokens";
import { useDevice, useViewportWidth, type Platform } from "../design/primitives";

/** Where Plugins is offered: on the PC only. A phone and a tablet (the app, the web UI below the desktop width of
 *  1 024 px, where the app's layouts take over, and a touch-only device at any width, such as an iPad at 1 024 px or a
 *  tablet in landscape) have no Plugins item, no JS plugin tab and no page of either kind; the desktop app keeps them
 *  at any window width (Spec 41 section 8.5). */
export function pluginsAvailable({ platform, width, desktop, touchOnly }: { platform: Platform; width: number; desktop: boolean; touchOnly: boolean }): boolean {
  return platform === "pc" && (desktop || (width >= breakpoint.desktop && !touchOnly));
}

// A touch-only device: its primary pointer is coarse and it has no fine pointer and nothing that hovers. A PC with a
// touch screen and a mouse or a trackpad has both, so it is not one.
const QUERIES = ["(pointer: coarse)", "(any-pointer: fine)", "(any-hover: hover)"] as const;

function matches(query: string): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(query).matches;
}

export function touchOnlyDevice(): boolean {
  return matches(QUERIES[0]) && !matches(QUERIES[1]) && !matches(QUERIES[2]);
}

function subscribe(listener: () => void): () => void {
  if (typeof window.matchMedia !== "function") {
    return () => undefined;
  }
  const lists = QUERIES.map((query) => window.matchMedia(query));
  for (const list of lists) {
    list.addEventListener("change", listener);
  }
  return () => {
    for (const list of lists) {
      list.removeEventListener("change", listener);
    }
  };
}

export function usePluginsAvailable(): boolean {
  const { platform } = useDevice();
  const width = useViewportWidth();
  const touchOnly = useSyncExternalStore(subscribe, touchOnlyDevice);
  return pluginsAvailable({ platform, width, desktop: isDesktop(), touchOnly });
}
