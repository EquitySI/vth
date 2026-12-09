import { createContext, useContext, useSyncExternalStore, type ReactNode } from "react";
import { breakpoint } from "../tokens/tokens";

// Which product the screen is drawn for, and how wide the window is. The PC (desktop app and web)
// is one workspace; the app (tablet and phone) is a tab bar or a side rail. A screen reads the
// device to decide what it offers (the table of Spec 16 section 12.2), never to style itself.

export type Platform = "pc" | "app";
/** The app's width class: below 700 pt a phone, from 700 a tablet, from 1 100 a wide tablet. */
export type WidthClass = "phone" | "tablet" | "tabletWide";

export interface Device {
  platform: Platform;
  widthClass: WidthClass;
  /** An app screen drawn in a desktop window (Pair): it keeps the look it had there before the phone's. */
  classic?: boolean | undefined;
}

const DeviceContext = createContext<Device>({ platform: "pc", widthClass: "tabletWide" });

export function useDevice(): Device {
  return useContext(DeviceContext);
}

export function DeviceProvider({ value, children }: { value: Device; children: ReactNode }) {
  return <DeviceContext.Provider value={value}>{children}</DeviceContext.Provider>;
}

/** What the app's shell lends to the screen under it: the open tab's views, drawn under a large title, and the PC
 * the phone is paired with. */
export interface ShellSlots {
  views?: ReactNode | undefined;
  host?: { name: string; word: string; tone: "success" | "warning" | "danger" | "muted" } | undefined;
}

const ShellContext = createContext<ShellSlots>({});

export function useShellSlots(): ShellSlots {
  return useContext(ShellContext);
}

export function ShellSlotsProvider({ value, children }: { value: ShellSlots; children: ReactNode }) {
  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

function subscribe(listener: () => void): () => void {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

// A window below this is not one a person works in (a hidden frame, a tool resizing the page for a
// screenshot): the last real width stays, so the screen does not swap platforms and lose its state.
const SMALLEST_WINDOW = 200;
let lastWidth = 0;

function viewportWidth(): number {
  const width = window.innerWidth;
  if (width >= SMALLEST_WINDOW || lastWidth === 0) {
    lastWidth = width;
  }
  return lastWidth;
}

/** The width of the window in px; the same on every render until it resizes. */
export function useViewportWidth(): number {
  return useSyncExternalStore(subscribe, viewportWidth);
}

export function widthClassOf(width: number): WidthClass {
  if (width >= breakpoint.tabletWide) {
    return "tabletWide";
  }
  return width >= breakpoint.phone ? "tablet" : "phone";
}

/** The PC workspace from the desktop width up, the app below it (the widths of design.json). */
export function usePlatformForViewport(): Platform {
  return useViewportWidth() >= breakpoint.desktop ? "pc" : "app";
}

export interface AdaptiveProps {
  pc: ReactNode;
  app: ReactNode;
}

/** Draws the PC version of a screen in a wide window and the app version in a narrow one. */
export function Adaptive({ pc, app }: AdaptiveProps) {
  return usePlatformForViewport() === "pc" ? pc : app;
}
