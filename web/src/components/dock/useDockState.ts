import { useCallback, useState } from "react";
import type { DockState } from "../../api/dock-types";
import { DOCK_DEFAULT, DOCK_MAX, DOCK_MIN, DOCK_SHEET_BELOW } from "../../screens/dock/size";

/** The browser key of the dock state, the shell's store of the dock: open, width, agent, sessions, page context. */
export const DOCK_KEY = "vt-dock";
export const DOCK_MIN_WIDTH = DOCK_MIN;
export const DOCK_MAX_WIDTH = DOCK_MAX;
export const DOCK_DEFAULT_WIDTH = DOCK_DEFAULT;
export { DOCK_SHEET_BELOW };
export const CHIEF_ID = "father";

/** The stored width within the dock's own bounds; the room beside the page narrows what is drawn, not what is kept. */
const clampWidth = (n: number) => Math.min(DOCK_MAX_WIDTH, Math.max(DOCK_MIN_WIDTH, Math.round(n)));

function defaults(): DockState {
  let wide = true;
  try {
    wide = window.innerWidth >= DOCK_SHEET_BELOW;
  } catch {
    wide = true;
  }
  return { open: wide, width: DOCK_DEFAULT_WIDTH, bot: CHIEF_ID, sessionByBot: {}, sendContext: true };
}

/** Reads the stored state; anything that is missing or of the wrong type falls back to its default. */
export function readDockState(): DockState {
  const base = defaults();
  try {
    const raw = localStorage.getItem(DOCK_KEY);
    if (!raw) return base;
    const v: unknown = JSON.parse(raw);
    if (!v || typeof v !== "object") return base;
    const o = v as Record<string, unknown>;
    const by: Record<string, string> = {};
    if (o.sessionByBot && typeof o.sessionByBot === "object") {
      for (const [k, id] of Object.entries(o.sessionByBot)) if (typeof id === "string" && id) by[k] = id;
    }
    return {
      open: typeof o.open === "boolean" ? o.open : base.open,
      width: typeof o.width === "number" && Number.isFinite(o.width) ? clampWidth(o.width) : base.width,
      bot: typeof o.bot === "string" && o.bot ? o.bot : base.bot,
      sessionByBot: by,
      sendContext: typeof o.sendContext === "boolean" ? o.sendContext : base.sendContext,
    };
  } catch {
    return base;
  }
}

function writeDockState(state: DockState) {
  try {
    localStorage.setItem(DOCK_KEY, JSON.stringify(state));
  } catch {
    // A browser without storage keeps the state for this page only.
  }
}

/** The dock state, read from `localStorage` once and written on every change. */
export function useDockState() {
  const [state, setState] = useState<DockState>(readDockState);
  const patch = useCallback((change: Partial<DockState> | ((s: DockState) => Partial<DockState>)) => {
    setState((s) => {
      const next = { ...s, ...(typeof change === "function" ? change(s) : change) };
      next.width = clampWidth(next.width);
      writeDockState(next);
      return next;
    });
  }, []);
  return [state, patch] as const;
}
