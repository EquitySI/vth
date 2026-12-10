import { createContext, useContext, useEffect, useState } from "react";
import { AccessibilityInfo, Platform, type TextStyle } from "react-native";
import { useTheme } from "../../theme/ThemeProvider";
import { appFontSize, elevation, fontWeight, themes, type ColorTheme } from "../tokens/tokens";
import type { Tone } from "./text";

// What the primitives read to draw themselves: the design's colors for the app's theme (light or dark, the person's
// pick or the system's), the app's type scale, and the ink an icon takes from the text beside it. A primitive
// writes no color of its own: every value comes from `../tokens/tokens`.

// The app's page and its cards stand where the workspace's canvas and surface do (layout.module.css, `.appPage`).
function inApp(theme: ColorTheme): ColorTheme {
  return { ...theme, bg: { ...theme.bg, canvas: theme.app.page, surface: theme.app.card } };
}

const APP_THEMES = { light: inApp(themes.light), dark: inApp(themes.dark) } as const;

/** The design's colors for the theme the app is in (the person's pick or the system's). */
export function useColors(): ColorTheme {
  return useTheme().isDark ? APP_THEMES.dark : APP_THEMES.light;
}

/** What a raised control or card casts: the design's elevation as a shadow and an Android elevation. */
export const shadow = {
  popover: { elevation: 6, shadowColor: elevation.scrim, shadowOffset: { width: 0, height: 8 }, shadowOpacity: 0.5, shadowRadius: 12 },
  dialog: { elevation: 12, shadowColor: elevation.scrim, shadowOffset: { width: 0, height: 16 }, shadowOpacity: 0.6, shadowRadius: 24 },
  sheet: { elevation: 12, shadowColor: elevation.scrim, shadowOffset: { width: 0, height: -8 }, shadowOpacity: 0.5, shadowRadius: 16 },
} as const;

export const SCRIM = elevation.scrim;

/** The app's type is one step larger than the workspace's. */
export const size = appFontSize;

export const weight: Record<"regular" | "medium" | "bold", TextStyle["fontWeight"]> = {
  regular: String(fontWeight.regular) as TextStyle["fontWeight"],
  medium: String(fontWeight.medium) as TextStyle["fontWeight"],
  bold: String(fontWeight.bold) as TextStyle["fontWeight"],
};

export const MONO = Platform.select({ ios: "Menlo", default: "monospace" });

/** Tabular figures for numbers that line up in a column. */
export const TABULAR: TextStyle = { fontVariant: ["tabular-nums"] };

/** The color of a tone of text. */
export function toneColor(colors: ColorTheme, tone: Tone | undefined): string {
  switch (tone) {
    case "muted":
      return colors.text.muted;
    case "faint":
      return colors.text.faint;
    case "success":
      return colors.status.success;
    case "warning":
      return colors.status.warning;
    case "danger":
      return colors.status.danger;
    case "info":
      return colors.status.info;
    default:
      return colors.text.default;
  }
}

/** The color of what is drawn in text's ink: an icon takes it, as `currentColor` does on the web. */
export const InkContext = createContext<string | null>(null);

export function useInk(): string {
  const colors = useColors();
  return useContext(InkContext) ?? colors.text.default;
}

/** Whether the system asks for less motion: the moving light of a loading part and the spinners stop. */
export function useReduceMotion(): boolean {
  const [reduce, setReduce] = useState(false);
  useEffect(() => {
    let live = true;
    AccessibilityInfo.isReduceMotionEnabled()
      .then((on) => {
        if (live) {
          setReduce(on);
        }
      })
      .catch(() => undefined);
    const subscription = AccessibilityInfo.addEventListener("reduceMotionChanged", setReduce);
    return () => {
      live = false;
      subscription.remove();
    };
  }, []);
  return reduce;
}

/** A color of the tokens with some of its own opacity: the moving light over a placeholder. */
export function withAlpha(hex: string, alpha: number): string {
  const channel = (at: number) => Number.parseInt(hex.slice(at, at + 2), 16);
  return `rgba(${channel(1)}, ${channel(3)}, ${channel(5)}, ${alpha})`;
}

/** `share` percent of `over` mixed into `base`: a tint of a status color on the surface. */
export function mixColors(over: string, base: string, share: number): string {
  const channel = (hex: string, at: number) => Number.parseInt(hex.slice(at, at + 2), 16);
  const part = (at: number) => Math.round((channel(over, at) * share + channel(base, at) * (100 - share)) / 100);
  return `rgb(${part(1)}, ${part(3)}, ${part(5)})`;
}
