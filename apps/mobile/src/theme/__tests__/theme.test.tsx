import React from "react";
import { render, renderHook, screen, act, waitFor } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { StyleSheet, Text, TextInput } from "react-native";
import { ThemeProvider, useTheme } from "../ThemeProvider";
import { PREFS_STORAGE_KEY, PrefsStore, THEME_STORAGE_KEY } from "../../prefs/store";
import { accents, appDensity, target } from "../../design/tokens/tokens";
import { useColors, useDensity } from "../../design/primitives/theme";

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

  it("persists selected theme mode into AsyncStorage with the other choices of this device", async () => {
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <ThemeProvider>{children}</ThemeProvider>
    );

    const { result } = await renderHook(() => useTheme(), { wrapper });

    await act(async () => {
      result.current.setMode("dark");
    });

    expect(result.current.mode).toBe("dark");
    expect(result.current.isDark).toBe(true);
    expect(AsyncStorage.setItem).toHaveBeenLastCalledWith(PREFS_STORAGE_KEY, expect.stringContaining('"theme":"dark"'));

    await act(async () => {
      result.current.setMode("light");
    });

    expect(result.current.mode).toBe("light");
    expect(result.current.isDark).toBe(false);
    expect(AsyncStorage.setItem).toHaveBeenLastCalledWith(PREFS_STORAGE_KEY, expect.stringContaining('"theme":"light"'));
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

  async function lookOf(kept: Record<string, string>) {
    await AsyncStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(kept));
    const store = new PrefsStore();
    await store.load();
    const wrapper = ({ children }: { children: React.ReactNode }) => <ThemeProvider store={store}>{children}</ThemeProvider>;
    return { wrapper, ...(await renderHook(() => ({ colors: useColors(), density: useDensity() }), { wrapper })) };
  }

  it("puts the accent in the place of the blue and leaves the states alone", async () => {
    const { result } = await lookOf({ accent: "teal", theme: "light" });
    const { colors } = result.current;
    expect(colors.text.link).toBe(accents.teal.light.text);
    expect(colors.border.focus).toBe(accents.teal.light.fill);
    expect(colors.status).toMatchObject({ info: accents.teal.light.text, infoFill: accents.teal.light.fill, infoBg: accents.teal.light.tint });
    const { result: blue } = await lookOf({ accent: "blue", theme: "light" });
    expect(colors.status.danger).toBe(blue.current.colors.status.danger);
    expect(colors.status.success).toBe(blue.current.colors.status.success);
  });

  it.each(["compact", "standard", "roomy"] as const)("never makes a row lower than the touch target (%s)", async (density) => {
    const { result } = await lookOf({ density });
    expect(result.current.density).toEqual(appDensity[density]);
    expect(result.current.density.rowMin).toBeGreaterThanOrEqual(target.touch);
  });

  it("multiplies every text, and keeps a field at 16 or more", async () => {
    const drawn = async (textSize: string) => {
      const { wrapper, unmount } = await lookOf({ textSize });
      await unmount();
      const view = await render(
        <>
          <Text style={{ fontSize: 14, lineHeight: 20 }}>Words</Text>
          <TextInput accessibilityLabel="Message" style={{ fontSize: 16 }} />
        </>,
        { wrapper },
      );
      const sizes = [screen.getByText("Words"), screen.getByLabelText("Message")].map((node) => StyleSheet.flatten(node.props.style));
      await view.unmount();
      return sizes;
    };
    expect(await drawn("largest")).toMatchObject([{ fontSize: 18, lineHeight: 26 }, { fontSize: 21 }]);
    expect(await drawn("small")).toMatchObject([{ fontSize: 13, lineHeight: 18 }, { fontSize: 16 }]);
  });
});
