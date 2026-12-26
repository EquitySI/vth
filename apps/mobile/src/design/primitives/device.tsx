import { createContext, useContext, type ReactNode } from "react";
import { useWindowDimensions } from "react-native";
import { breakpoint } from "../tokens/tokens";

// Which product the screen is drawn for, and how wide the window is. This is the app: a tab bar on a phone, a side
// rail on a tablet. A screen reads the device to decide what it offers (the table of Spec 16 section 12.2), never to
// style itself. Without a provider the device is the phone or the tablet the window says.

export type Platform = "pc" | "app";
/** The app's width class: below 700 pt a phone, from 700 a tablet, from 1 100 a wide tablet. */
export type WidthClass = "phone" | "tablet" | "tabletWide";

export interface Device {
  platform: Platform;
  widthClass: WidthClass;
  /** An app screen drawn in a desktop window (Pair): it keeps the look it had there before the phone's. */
  classic?: boolean | undefined;
}

const DeviceContext = createContext<Device | null>(null);

export function widthClassOf(width: number): WidthClass {
  if (width >= breakpoint.tabletWide) {
    return "tabletWide";
  }
  return width >= breakpoint.phone ? "tablet" : "phone";
}

/** The width of the window in points; it changes when the window does. */
export function useViewportWidth(): number {
  return useWindowDimensions().width;
}

export function useDevice(): Device {
  const given = useContext(DeviceContext);
  const width = useViewportWidth();
  return given ?? { platform: "app", widthClass: widthClassOf(width) };
}

export function DeviceProvider({ value, children }: { value: Device; children: ReactNode }) {
  return <DeviceContext.Provider value={value}>{children}</DeviceContext.Provider>;
}

/** The computer the app is on, for the line under a large title. */
export interface ShellHost {
  /** null before it is known. */
  name: string | null;
  word: string;
  tone: "success" | "warning" | "danger" | "muted";
  /** Pressed, it leads to the paired computers. */
  onPress?: (() => void) | undefined;
}

/** What the app's shell lends to the screen under it. */
export interface ShellSlots {
  host?: ShellHost | undefined;
}

const ShellContext = createContext<ShellSlots>({});

export function useShellSlots(): ShellSlots {
  return useContext(ShellContext);
}

export function ShellSlotsProvider({ value, children }: { value: ShellSlots; children: ReactNode }) {
  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

/** The PC workspace from the desktop width up, the app below it (the widths of design.json). On the phone and
 * the tablet it is always the app. */
export function usePlatformForViewport(): Platform {
  return "app";
}

export interface AdaptiveProps {
  pc: ReactNode;
  app: ReactNode;
}

/** Draws the PC version of a screen in a wide window and the app version in a narrow one: here the app's. */
export function Adaptive({ app }: AdaptiveProps) {
  return <>{app}</>;
}
