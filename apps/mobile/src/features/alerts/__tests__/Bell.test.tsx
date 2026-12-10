import React from "react";
import { cleanup, fireEvent, render } from "@testing-library/react-native";
import { useRouter } from "expo-router";
import { I18nProvider } from "../../../i18n";
import * as providerModule from "../../../connection/provider";
import { colors } from "../../../theme/tokens";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { Bell } from "../Bell";
import { badgeText, badgeColors } from "../badge";
import * as counts from "../AlertCountsProvider";
import type { AlertCountsValue } from "../AlertCountsProvider";

jest.mock("expo-router", () => ({ useRouter: jest.fn() }));
jest.mock("../../../connection/provider", () => ({
  ...jest.requireActual("../../../connection/provider"),
  useConnection: jest.fn(),
}));
jest.mock("../AlertCountsProvider", () => ({
  ...jest.requireActual("../AlertCountsProvider"),
  useAlertCounts: jest.fn(),
}));

const push = jest.fn();
// The badge is hidden from a screen reader (the bell's name carries the count), so tests ask for it.
const HIDDEN = { includeHiddenElements: true };

function mockCounts(value: Partial<AlertCountsValue>) {
  (counts.useAlertCounts as jest.Mock).mockReturnValue({
    counts: null,
    state: "ready",
    refresh: jest.fn(),
    ...value,
  });
}

function mockConnection(state = "connected") {
  (providerModule.useConnection as jest.Mock).mockReturnValue({ state });
}

const renderBell = (locale: "en" | "vi" = "en") =>
  render(
    <I18nProvider initialLocale={locale}>
      <ThemeProvider initialMode="light">
        <Bell />
      </ThemeProvider>
    </I18nProvider>
  );

function flat(style: unknown): Record<string, unknown> {
  return Object.assign({}, ...(Array.isArray(style) ? style.flat(Infinity) : [style]));
}

describe("badgeText (Spec 30 section 14.9)", () => {
  it("is hidden at 0, the number up to 99 and 99+ above", () => {
    expect(badgeText(0)).toBeUndefined();
    expect(badgeText(-1)).toBeUndefined();
    expect(badgeText(1)).toBe("1");
    expect(badgeText(99)).toBe("99");
    expect(badgeText(100)).toBe("99+");
    expect(badgeText(5000)).toBe("99+");
  });

  it("colours by the worst unread severity: danger, warning, muted", () => {
    expect(badgeColors("critical", colors.light, false).background).toBe(colors.light.danger);
    expect(badgeColors("warning", colors.light, false).background).toBe(colors.light.warning);
    expect(badgeColors("info", colors.light, false).background).toBe(colors.light.textSecondary);
    expect(badgeColors(null, colors.light, false).background).toBe(colors.light.textSecondary);
    expect(badgeColors("critical", colors.dark, true).background).toBe(colors.dark.danger);
  });
});

describe("Bell", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useRouter as jest.Mock).mockReturnValue({ push });
    mockConnection();
  });
  afterEach(async () => {
    await cleanup();
  });

  it("hides the badge at 0 and says so for a screen reader", async () => {
    mockCounts({ counts: { unread: 0, worst: null, newest: "al_1" } });
    const { getByTestId, queryByTestId } = await renderBell();
    expect(queryByTestId("alerts-bell-badge", HIDDEN)).toBeNull();
    expect(getByTestId("alerts-bell").props.accessibilityLabel).toBe("Alerts, none unread");
  });

  it("shows the number, 99 at 99 and 99+ at 100", async () => {
    mockCounts({ counts: { unread: 99, worst: "info", newest: "al_1" } });
    const first = await renderBell();
    expect(first.getByTestId("alerts-bell-badge", HIDDEN)).toHaveTextContent("99");
    await cleanup();
    mockCounts({ counts: { unread: 100, worst: "info", newest: "al_1" } });
    const second = await renderBell();
    expect(second.getByTestId("alerts-bell-badge", HIDDEN)).toHaveTextContent("99+");
  });

  it("is in the colour of the worst severity", async () => {
    const cases = [
      ["critical", colors.light.danger],
      ["warning", colors.light.warning],
      ["info", colors.light.textSecondary],
    ] as const;
    for (const [worst, expected] of cases) {
      mockCounts({ counts: { unread: 3, worst, newest: "al_3" } });
      const { getByTestId } = await renderBell();
      expect(flat(getByTestId("alerts-bell-badge", HIDDEN).props.style).backgroundColor).toBe(expected);
      await cleanup();
    }
  });

  it("names the count and the worst severity in words", async () => {
    mockCounts({ counts: { unread: 5, worst: "critical", newest: "al_5" } });
    const { getByTestId } = await renderBell();
    expect(getByTestId("alerts-bell").props.accessibilityLabel).toBe("Alerts, 5 unread, worst severity Critical");
  });

  it("speaks Vietnamese when the language is Vietnamese", async () => {
    mockCounts({ counts: { unread: 5, worst: "warning", newest: "al_5" } });
    const { getByTestId } = await renderBell("vi");
    expect(getByTestId("alerts-bell").props.accessibilityLabel).toBe("Cảnh báo, 5 chưa đọc, mức nặng nhất: Chú ý");
  });

  it("shows the bell without a number while the first answer has not come", async () => {
    mockCounts({ counts: null, state: "loading" });
    const { getByTestId, queryByTestId } = await renderBell();
    expect(getByTestId("alerts-bell")).toBeTruthy();
    expect(queryByTestId("alerts-bell-badge", HIDDEN)).toBeNull();
  });

  it("dims the last count after an error, and while the PC cannot be reached", async () => {
    mockCounts({ counts: { unread: 2, worst: "warning", newest: "al_2" }, state: "error" });
    const error = await renderBell();
    expect(flat(error.getByTestId("alerts-bell").props.style).opacity).toBeLessThan(1);
    await cleanup();

    mockCounts({ counts: { unread: 2, worst: "warning", newest: "al_2" }, state: "ready" });
    mockConnection("unreachable");
    const unreachable = await renderBell();
    expect(flat(unreachable.getByTestId("alerts-bell").props.style).opacity).toBeLessThan(1);
    await cleanup();

    mockConnection("connected");
    const fine = await renderBell();
    expect(flat(fine.getByTestId("alerts-bell").props.style).opacity ?? 1).toBe(1);
  });

  it("is gone when the PC refused alerts (FORBIDDEN_COMMAND)", async () => {
    mockCounts({ counts: null, state: "forbidden" });
    const { queryByTestId } = await renderBell();
    expect(queryByTestId("alerts-bell")).toBeNull();
    expect(queryByTestId("alerts-bell-badge", HIDDEN)).toBeNull();
  });

  it("opens /alerts", async () => {
    mockCounts({ counts: { unread: 1, worst: "info", newest: "al_1" } });
    const { getByTestId } = await renderBell();
    await fireEvent.press(getByTestId("alerts-bell"));
    expect(push).toHaveBeenCalledWith("/alerts");
  });

  it("is at least 44 by 44 points", async () => {
    mockCounts({ counts: { unread: 1, worst: "info", newest: "al_1" } });
    const { getByTestId } = await renderBell();
    const style = flat(getByTestId("alerts-bell").props.style);
    expect(style.minWidth).toBeGreaterThanOrEqual(44);
    expect(style.minHeight).toBeGreaterThanOrEqual(44);
  });
});
