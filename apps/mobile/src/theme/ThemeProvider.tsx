import React, { createContext, useContext, useState, useMemo, useEffect } from "react";
import { useColorScheme } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { colors, spacing, typography, minTouchTarget } from "./tokens";

export type ThemeMode = "system" | "light" | "dark";

export const THEME_STORAGE_KEY = "vt.theme";

export interface ThemeContextValue {
  mode: ThemeMode;
  isDark: boolean;
  colors: typeof colors.light;
  spacing: typeof spacing;
  typography: typeof typography;
  minTouchTarget: number;
  setMode: (mode: ThemeMode) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({
  children,
  initialMode = "system",
}: {
  children: React.ReactNode;
  initialMode?: ThemeMode;
}) {
  const systemColorScheme = useColorScheme();
  const [mode, setModeState] = useState<ThemeMode>(initialMode);

  useEffect(() => {
    let mounted = true;
    AsyncStorage.getItem(THEME_STORAGE_KEY)
      .then((saved) => {
        if (!mounted || !saved) return;
        if (saved === "system" || saved === "light" || saved === "dark") {
          setModeState(saved);
        }
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, []);

  const setMode = (newMode: ThemeMode) => {
    setModeState(newMode);
    AsyncStorage.setItem(THEME_STORAGE_KEY, newMode).catch(() => {});
  };

  const isDark =
    mode === "dark" || (mode === "system" && systemColorScheme === "dark");

  const activeColors = isDark ? colors.dark : colors.light;

  const value = useMemo(
    () => ({
      mode,
      isDark,
      colors: activeColors,
      spacing,
      typography,
      minTouchTarget,
      setMode,
    }),
    [mode, isDark, activeColors]
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return ctx;
}
