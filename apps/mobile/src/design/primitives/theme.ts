import { createContext, useContext, useEffect, useState } from "react";
import { AccessibilityInfo, Platform, useWindowDimensions, type TextStyle } from "react-native";
import { TextScaleContext, useTheme } from "../../theme/ThemeProvider";
import type { AccentId } from "../contract/appPrefs";
import { accents, appDensity, appFontSize, elevation, fontWeight, themes, type ColorTheme, type ThemeName } from "../tokens/tokens";
import type { Tone } from "./text";

// What the primitives read to draw themselves: the design's colors for the app's theme (light or dark, the person's
// pick or the system's), the app's type scale, and the ink an icon takes from the text beside it. A primitive
// writes no color of its own: every value comes from `../tokens/tokens`.

// The app's page and its cards stand where the workspace's canvas and surface do (layout.module.css, `.appPage`).
function inApp(theme: ColorTheme): ColorTheme {
  return { ...theme, bg: { ...theme.bg, canvas: theme.app.page, surface: theme.app.card } };
}

// An accent takes the place of the blue: links, focus, and the marks and tints of "info". The ring is the fill on a light
// page and the text colour on a dark one, as the blue's is.
function inAccent(name: ThemeName, accent: AccentId): ColorTheme {
  const theme = inApp(themes[name]);
  const { text, fill, tint } = accents[accent][name];
  return {
    ...theme,
    text: { ...theme.text, link: text },
    border: { ...theme.border, focus: name === "light" ? fill : text },
    status: { ...theme.status, info: text, infoFill: fill, infoBg: tint },
  };
}

const drawn = new Map<string, ColorTheme>();

/** The design's colors for the theme the app is in (the person's pick or the system's) and the accent they picked. */
export function useColors(): ColorTheme {
  const { isDark, accent } = useTheme();
  const name = isDark ? "dark" : "light";
  const key = `${name} ${accent}`;
  const known = drawn.get(key);
  if (known) {
    return known;
  }
  const made = inAccent(name, accent);
  drawn.set(key, made);
  return made;
}

/** The least height of a list's row and the room over and under its text; a row is never under the touch target. */
export function useDensity(): { rowMin: number; rowPad: number } {
  return appDensity[useTheme().density];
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

/** A size of text, or the height of its line, as the phone draws it: in the person's text size of the app and of the phone. */
export function useDrawn(points: number): number {
  const { fontScale } = useWindowDimensions();
  return Math.round(points * useContext(TextScaleContext)) * fontScale;
}

/** Text larger than the app's own largest size gives alone: the phone's size comes on top of it. What stands side by side at every
 * smaller size stands one under the other here. */
export function useHugeText(): boolean {
  return useDrawn(100) > 135;
}

export const weight: Record<"regular" | "medium" | "bold", TextStyle["fontWeight"]> = {
  regular: String(fontWeight.regular) as TextStyle["fontWeight"],
  medium: String(fontWeight.medium) as TextStyle["fontWeight"],
  bold: String(fontWeight.bold) as TextStyle["fontWeight"],
};

export const MONO = Platform.select({ ios: "Menlo", default: "monospace" });

/** Tabular figures for numbers that line up in a column. */
export const TABULAR: TextStyle = { fontVariant: ["tabular-nums"] };

/** The size of a large figure: one with a long number is smaller, so the number stays on one line of a small phone at the largest
 * text. A number is not broken inside, and never cut. */
export function figureSize(value: string, usual: number): number {
  return value.split(" ").some((word) => word.length > 12) ? Math.min(usual, size.xl) : usual;
}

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

/** A switch of the system's accessibility settings. What it said last is kept, so what is drawn next starts with that. */
function systemSwitch(event: "reduceMotionChanged" | "screenReaderChanged", read: () => Promise<boolean>): () => boolean {
  let last = false;
  return function useSwitch() {
    const [on, setOn] = useState(last);
    useEffect(() => {
      let live = true;
      const take = (next: boolean) => {
        last = next;
        if (live) {
          setOn(next);
        }
      };
      read()
        .then(take)
        .catch(() => undefined);
      const subscription = AccessibilityInfo.addEventListener(event, take);
      return () => {
        live = false;
        subscription.remove();
      };
    }, []);
    return on;
  };
}

/** Whether the system asks for less motion: the moving light of a loading part and the spinners stop, and no sheet slides. */
export const useReduceMotion = systemSwitch("reduceMotionChanged", () => AccessibilityInfo.isReduceMotionEnabled());

/** Whether a screen reader reads the app. */
export const useScreenReader = systemSwitch("screenReaderChanged", () => AccessibilityInfo.isScreenReaderEnabled());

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
