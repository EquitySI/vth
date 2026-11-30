import React from "react";
import { Text } from "react-native";
import { render, renderHook, act, waitFor, cleanup } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  en,
  vi,
  I18nProvider,
  LocaleProvider,
  useI18n,
  LOCALE_STORAGE_KEY,
  DEFAULT_LOCALE,
} from "../index";

function collectShape(obj: Record<string, unknown>, prefix = ""): Map<string, string> {
  const entries = new Map<string, string>();
  for (const key of Object.keys(obj).sort()) {
    const path = prefix ? `${prefix}.${key}` : key;
    const val = obj[key];
    if (typeof val === "object" && val !== null) {
      for (const [childPath, childType] of collectShape(
        val as Record<string, unknown>,
        path
      )) {
        entries.set(childPath, childType);
      }
    } else {
      entries.set(path, typeof val);
    }
  }
  return entries;
}

describe("i18n dictionaries & provider", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
  });

  afterEach(() => {
    cleanup();
  });

  it("has 1:1 key and value-type parity between en and vi", () => {
    const enShape = collectShape(en as unknown as Record<string, unknown>);
    const viShape = collectShape(vi as unknown as Record<string, unknown>);

    expect(Array.from(viShape.keys())).toEqual(Array.from(enShape.keys()));
    for (const [key, type] of enShape.entries()) {
      expect(viShape.get(key)).toBe(type);
    }
  });

  it("has non-empty string values in both en and vi", () => {
    const checkValues = (obj: Record<string, unknown>, prefix = "") => {
      for (const [key, val] of Object.entries(obj)) {
        const path = prefix ? `${prefix}.${key}` : key;
        if (typeof val === "string") {
          expect({ path, empty: val.trim().length === 0 }).toEqual({
            path,
            empty: false,
          });
        } else if (typeof val === "object" && val !== null) {
          checkValues(val as Record<string, unknown>, path);
        }
      }
    };
    checkValues(en as unknown as Record<string, unknown>);
    checkValues(vi as unknown as Record<string, unknown>);
  });

  it("preserves quant, trading, and technical terms in original English inside vi", () => {
    expect(vi.tabs.paper).toBe("Paper");
    expect(vi.tabs.connectors).toBe("Connectors");
    expect(vi.tabs.alphas).toBe("Alphas");
    expect(vi.tabs.datasets).toBe("Datasets");
    expect(vi.tabs.runs).toBe("Runs");
    expect(vi.alphas.returnSharpe("+12%", "1.8")).toContain("Sharpe:");
    expect(vi.alphas.returnSharpe("+12%", "1.8")).toContain("Return:");
    expect(vi.data.colTotalReturn).toBe("Total Return");
    expect(vi.data.colMaxDd).toBe("Max DD");
    expect(vi.data.colMeanVol).toBe("Mean Vol");
    expect(vi.paper.title).toBe("Paper Trading");
    expect(vi.paper.equity).toBe("Equity");
    expect(vi.paper.cash).toBe("Cash");
    expect(vi.paper.drawdown).toBe("Drawdown");
    expect(vi.paper.stopAndFlatten).toBe("Stop & Flatten");
    expect(vi.paper.bars).toBe("Bars:");
    expect(vi.paper.fills).toBe("Fills:");
    expect(vi.paper.decisions).toBe("Decisions:");
    expect(vi.connectors.buyingPower).toBe("Buying power");
    expect(vi.connectors.openOrdersTitle).toBe("Open orders");
    expect(vi.connectors.filledQty("0.5")).toBe("0.5 filled");
    expect(vi.connectors.recentFillsTitle).toBe("Recent fills");
    expect(vi.connectors.statusHalted).toBe("Halted");
    expect(vi.pair.certFingerprint).toContain("SHA-256");
    expect(vi.chat.harness).toBe("Harness");
    expect(vi.chat.model).toBe("Model");
    expect(vi.chat.reasoning).toBe("Reasoning");
    expect(vi.runs.noRunsYet).toContain("backtest");
    expect(vi.paper.noSessionDescription).toContain("vth paper start");
  });

  it("provides a safe default 'en' context when used outside I18nProvider", async () => {
    function IsolatedLabel() {
      const { locale, t } = useI18n();
      return <Text testID="isolated-text">{`${locale}:${t.tabs.settings}`}</Text>;
    }

    const { getByTestId } = await render(<IsolatedLabel />);
    expect(getByTestId("isolated-text").props.children).toBe("en:Settings");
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
    expect(result.current.t.tabs.home).toBe("Home");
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
    expect(result.current.t.tabs.settings).toBe("Cài đặt");
    expect(AsyncStorage.setItem).toHaveBeenCalledWith("vt-mobile-locale", "vi");

    await act(async () => {
      result.current.setLocale("en");
    });

    expect(result.current.locale).toBe("en");
    expect(result.current.t.tabs.settings).toBe("Settings");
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
      expect(result.current.t.tabs.home).toBe("Trang chủ");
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
