import { breakpoint, layout } from "../../design/tokens/tokens";

// The width of the Agent Dock beside the page (UX-08j, design tokens `layout.dock*`): 560 px by default, 360 to 960 by its
// left edge, an arrow key moves it 16 px and Shift with an arrow 64 px. The page beside it keeps 640 px, so in a narrow
// body the dock stops short of its widest; below 900 px it is a sheet over the page and has no edge. Pure, so a test
// checks every number.

export const DOCK_MIN = layout.dockMin;
export const DOCK_DEFAULT = layout.dockDefault;
export const DOCK_MAX = layout.dockMax;
export const DOCK_STEP = layout.dockStep;
export const DOCK_STEP_BIG = layout.dockStepBig;
export const DOCK_PAGE_MIN = layout.dockPageMin;
/** Below this window width the dock is a sheet over the page. */
export const DOCK_SHEET_BELOW = breakpoint.window;

/** The widest the dock may be in a body `room` px wide (the window beside the sidebar): the page keeps `DOCK_PAGE_MIN`,
 * unless that would take the dock under its own least width. An unmeasured body (0) bounds nothing. */
export function dockLimit(room: number): number {
  return room > 0 ? Math.max(DOCK_MIN, Math.min(DOCK_MAX, room - DOCK_PAGE_MIN)) : DOCK_MAX;
}

/** A width the dock can have in that body. */
export function clampDock(width: number, room: number): number {
  return Math.min(dockLimit(room), Math.max(DOCK_MIN, Math.round(width)));
}

/** What the edge says of its width to a screen reader: why it stops where it does. */
export function dockWidthText(width: number, room: number): string {
  const widest = dockLimit(room);
  if (width >= widest) {
    return widest < DOCK_MAX ? `${width} pixels, the widest that leaves the page ${DOCK_PAGE_MIN} pixels` : `${width} pixels, the widest`;
  }
  return width <= DOCK_MIN ? `${width} pixels, the narrowest` : `${width} pixels`;
}

/** The width a key on the edge asks for, or null for a key the edge does not take. Left widens (the edge moves left with
 * the arrow), Right narrows; Shift moves four steps; Home and End are the least and the most. */
export function widthForKey(key: string, shift: boolean, width: number, room: number): number | null {
  const step = shift ? DOCK_STEP_BIG : DOCK_STEP;
  switch (key) {
    case "ArrowLeft":
      return clampDock(width + step, room);
    case "ArrowRight":
      return clampDock(width - step, room);
    case "Home":
      return DOCK_MIN;
    case "End":
      return dockLimit(room);
    default:
      return null;
  }
}

/** The width a drag from `start` (pointer at `fromX`) to `toX` gives: the edge is on the dock's left. */
export function widthForDrag(start: number, fromX: number, toX: number, room: number): number {
  return clampDock(start - (toX - fromX), room);
}

/** How the dock is drawn in a window `windowWidth` px wide: a sheet over the page, filling the body, or beside the page. */
export type DockMode = "sheet" | "maximized" | "beside";

export function dockMode(windowWidth: number, maximized: boolean): DockMode {
  if (windowWidth > 0 && windowWidth < DOCK_SHEET_BELOW) {
    return "sheet";
  }
  return maximized ? "maximized" : "beside";
}
