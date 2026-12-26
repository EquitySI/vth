import React from "react";
import { Text } from "react-native";
import { render, renderHook, act, waitFor, cleanup } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  I18nProvider,
  LocaleProvider,
  useI18n,
  LOCALE_STORAGE_KEY,
  DEFAULT_LOCALE,
} from "../index";

describe("the language of the app", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
  });

  afterEach(() => {
    cleanup();
  });

  it("provides a safe default 'en' context when used outside I18nProvider", async () => {
    function IsolatedLabel() {
      const { locale } = useI18n();
      return <Text testID="isolated-text">{locale}</Text>;
    }

    const { getByTestId } = await render(<IsolatedLabel />);
    expect(getByTestId("isolated-text").props.children).toBe("en");
  });

  it("defaults to 'en' when AsyncStorage is empty and exports LocaleProvider alias", async () => {
    expect(LocaleProvider).toBe(I18nProvider);
    expect(LOCALE_STORAGE_KEY).toBe("vt-mobile-locale");
    expect(DEFAULT_LOCALE).toBe("en");

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <I18nProvider>{children}</I18nProvider>
    );

    const { result } = await renderHook(() => useI18n(), { wrapper });
    expect(result.current.locale).toBe("en");
  });

  it("switches locale and persists it to AsyncStorage under vt-mobile-locale", async () => {
    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <I18nProvider>{children}</I18nProvider>
    );

    const { result } = await renderHook(() => useI18n(), { wrapper });

    await act(async () => {
      result.current.setLocale("vi");
    });

    expect(result.current.locale).toBe("vi");
    expect(AsyncStorage.setItem).toHaveBeenCalledWith("vt-mobile-locale", "vi");

    await act(async () => {
      result.current.setLocale("en");
    });

    expect(result.current.locale).toBe("en");
    expect(AsyncStorage.setItem).toHaveBeenCalledWith("vt-mobile-locale", "en");
  });

  it("loads stored 'vi' locale from AsyncStorage on mount", async () => {
    await AsyncStorage.setItem(LOCALE_STORAGE_KEY, "vi");

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <I18nProvider>{children}</I18nProvider>
    );

    const { result } = await renderHook(() => useI18n(), { wrapper });

    await waitFor(() => {
      expect(result.current.locale).toBe("vi");
    });
  });

  it("ignores invalid stored locale values and keeps default 'en'", async () => {
    await AsyncStorage.setItem(LOCALE_STORAGE_KEY, "fr");

    const wrapper = ({ children }: { children: React.ReactNode }) => (
      <I18nProvider>{children}</I18nProvider>
    );

    const { result } = await renderHook(() => useI18n(), { wrapper });

    await waitFor(() => {
      expect(AsyncStorage.getItem).toHaveBeenCalledWith(LOCALE_STORAGE_KEY);
    });
    expect(result.current.locale).toBe("en");
  });
});
