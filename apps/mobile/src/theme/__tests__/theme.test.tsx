import React from "react";
import { renderHook, act, waitFor } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { ThemeProvider, useTheme, THEME_STORAGE_KEY } from "../ThemeProvider";

describe("ThemeProvider", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
  });

  it("defaults to system mode when storage is empty", async () => {
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ThemeProvider>{children}</ThemeProvider>
    );

    const { result } = await renderHook(() => useTheme(), { wrapper });

    expect(result.current.mode).toBe("system");
  });

  it("persists selected theme mode into AsyncStorage with key vt.theme", async () => {
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ThemeProvider>{children}</ThemeProvider>
    );

    const { result } = await renderHook(() => useTheme(), { wrapper });

    await act(async () => {
      result.current.setMode("dark");
    });

    expect(result.current.mode).toBe("dark");
    expect(result.current.isDark).toBe(true);
    expect(AsyncStorage.setItem).toHaveBeenCalledWith(THEME_STORAGE_KEY, "dark");

    await act(async () => {
      result.current.setMode("light");
    });

    expect(result.current.mode).toBe("light");
    expect(result.current.isDark).toBe(false);
    expect(AsyncStorage.setItem).toHaveBeenCalledWith(THEME_STORAGE_KEY, "light");
  });

  it("loads stored theme across restart from AsyncStorage", async () => {
    await AsyncStorage.setItem(THEME_STORAGE_KEY, "dark");

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ThemeProvider>{children}</ThemeProvider>
    );

    const { result } = await renderHook(() => useTheme(), { wrapper });

    await waitFor(() => {
      expect(result.current.mode).toBe("dark");
      expect(result.current.isDark).toBe(true);
    });
  });
});
