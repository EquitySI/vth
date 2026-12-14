import { isDesktop } from "../api/desktop";
import { breakpoint } from "../design/tokens/tokens";
import { useDevice, useViewportWidth, type Platform } from "../design/primitives";

/** Where Plugins is offered: on the PC only. A phone and a tablet (the app, and the web UI below the desktop width of
 *  1 024 px, where the app's layouts take over) have no Plugins item, no JS plugin tab and no page of either kind; the
 *  desktop app keeps them at any window width. */
export function pluginsAvailable({ platform, width, desktop }: { platform: Platform; width: number; desktop: boolean }): boolean {
  return platform === "pc" && (desktop || width >= breakpoint.desktop);
}

export function usePluginsAvailable(): boolean {
  const { platform } = useDevice();
  const width = useViewportWidth();
  return pluginsAvailable({ platform, width, desktop: isDesktop() });
}
