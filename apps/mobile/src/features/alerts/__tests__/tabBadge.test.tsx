import React from "react";
import { cleanup, render } from "@testing-library/react-native";
import TabsLayout from "../../../../app/(tabs)/_layout";
import * as providerModule from "../../../connection/provider";
import { colors } from "../../../theme/tokens";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import * as counts from "../AlertCountsProvider";

// The Tabs of expo-router need a navigator; the test keeps the options of each screen instead.
const screens: Record<string, Record<string, unknown>> = {};
jest.mock("expo-router", () => {
  const Tabs = function Tabs({ children }: { children: React.ReactNode }) {
    return <>{children}</>;
  };
  Tabs.Screen = function Screen({ name, options }: { name: string; options: Record<string, unknown> }) {
    screens[name] = options;
    return null;
  };
  return { Tabs };
});
jest.mock("../../../connection/provider", () => ({
  ...jest.requireActual("../../../connection/provider"),
  useConnection: jest.fn(),
}));
jest.mock("../AlertCountsProvider", () => ({
  ...jest.requireActual("../AlertCountsProvider"),
  useAlertCounts: jest.fn(),
}));
jest.mock("../../connectors/api", () => ({
  ...jest.requireActual("../../connectors/api"),
  listAccounts: jest.fn().mockResolvedValue([]),
}));

function mockCounts(value: Partial<counts.AlertCountsValue>) {
  (counts.useAlertCounts as jest.Mock).mockReturnValue({ counts: null, state: "ready", refresh: jest.fn(), ...value });
}

const renderLayout = () =>
  render(
    <ThemeProvider initialMode="light">
      <TabsLayout />
    </ThemeProvider>
  );

describe("the Home tab's badge (Spec 30 section 14.9)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    for (const key of Object.keys(screens)) delete screens[key];
    (providerModule.useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: null });
  });
  afterEach(async () => {
    await cleanup();
  });

  it("carries the unread count in the colour of the worst severity", async () => {
    mockCounts({ counts: { unread: 7, worst: "critical", newest: "al_7" } });
    await renderLayout();
    expect(screens.index.tabBarBadge).toBe("7");
    expect(screens.index.tabBarBadgeStyle).toMatchObject({ backgroundColor: colors.light.danger });
  });

  it("is 99+ above 99 and warning-coloured for a warning", async () => {
    mockCounts({ counts: { unread: 100, worst: "warning", newest: "al_100" } });
    await renderLayout();
    expect(screens.index.tabBarBadge).toBe("99+");
    expect(screens.index.tabBarBadgeStyle).toMatchObject({ backgroundColor: colors.light.warning });
  });

  it("is muted for info", async () => {
    mockCounts({ counts: { unread: 2, worst: "info", newest: "al_2" } });
    await renderLayout();
    expect(screens.index.tabBarBadgeStyle).toMatchObject({ backgroundColor: colors.light.textSecondary });
  });

  it("is hidden at 0, while loading and when the PC has no alerts", async () => {
    mockCounts({ counts: { unread: 0, worst: null, newest: "al_7" } });
    await renderLayout();
    expect(screens.index.tabBarBadge).toBeUndefined();
    await cleanup();

    mockCounts({ counts: null, state: "loading" });
    await renderLayout();
    expect(screens.index.tabBarBadge).toBeUndefined();
    await cleanup();

    mockCounts({ counts: null, state: "forbidden" });
    await renderLayout();
    expect(screens.index.tabBarBadge).toBeUndefined();
  });

  it("shows the last count dimmed after an error", async () => {
    mockCounts({ counts: { unread: 4, worst: "warning", newest: "al_4" }, state: "error" });
    await renderLayout();
    expect(screens.index.tabBarBadge).toBe("4");
    expect(screens.index.tabBarBadgeStyle).toMatchObject({ opacity: 0.5 });
  });

  it("changes no other tab", async () => {
    mockCounts({ counts: { unread: 4, worst: "warning", newest: "al_4" } });
    await renderLayout();
    for (const [name, options] of Object.entries(screens)) {
      if (name !== "index") {
        expect(options.tabBarBadge).toBeUndefined();
      }
    }
  });
});
