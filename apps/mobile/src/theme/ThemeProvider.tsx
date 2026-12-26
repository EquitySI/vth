import React, { createContext, useContext, useMemo, useState } from "react";
import { useColorScheme } from "react-native";
import type { AccentId, DensityId, TextSizeId } from "../design/contract/appPrefs";
import { appTextScale } from "../design/tokens/tokens";
import { prefsStore, useDevicePrefs, type PrefsStore } from "../prefs/store";
import { colors, spacing, typography, minTouchTarget } from "./tokens";

export type ThemeMode = "system" | "light" | "dark";

export interface ThemeContextValue {
  mode: ThemeMode;
  isDark: boolean;
  /** The colour of links, focus and marks (`accents` of the tokens). */
  accent: AccentId;
  textSize: TextSizeId;
  /** How close the rows of a list are (`appDensity` of the tokens). */
  density: DensityId;
  colors: typeof colors.light;
  spacing: typeof spacing;
  typography: typeof typography;
  minTouchTarget: number;
  setMode: (mode: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

/** What every text of the app is multiplied by; the text factory (`design/i18n/host.ts`) reads it. */
export const TextScaleContext = createContext<number>(1);

/** How the app looks, from what this device keeps: theme, accent, text size and density. */
export function ThemeProvider({
  children,
  initialMode = "system",
  store = prefsStore,
}: {
  children: React.ReactNode;
  /** The theme while the person picked none. */
  initialMode?: ThemeMode;
  store?: PrefsStore;
}) {
  const systemColorScheme = useColorScheme();
  const { prefs, change } = useDevicePrefs(store);
  const { theme, accent, textSize, density } = prefs;
  const [unpicked, setUnpicked] = useState<ThemeMode>(initialMode);
  const mode = theme === "auto" ? unpicked : theme;
  const isDark = mode === "dark" || (mode === "system" && systemColorScheme === "dark");
  const activeColors = isDark ? colors.dark : colors.light;

  const value = useMemo(
    () => ({
      mode,
      isDark,
      accent,
      textSize,
      density,
      colors: activeColors,
      spacing,
      typography,
      minTouchTarget,
      setMode: (next: ThemeMode) => {
        setUnpicked("system");
        change({ theme: next === "system" ? "auto" : next });
      },
    }),
    [mode, isDark, accent, textSize, density, activeColors, change],
  );

  return (
    <ThemeContext.Provider value={value}>
      <TextScaleContext.Provider value={appTextScale[textSize]}>{children}</TextScaleContext.Provider>
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return ctx;
}
