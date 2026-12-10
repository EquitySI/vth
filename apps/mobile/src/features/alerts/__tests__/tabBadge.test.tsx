import React, { useEffect } from "react";
import { cleanup, screen, within } from "@testing-library/react-native";
import TabsLayout from "../../../../app/(tabs)/_layout";
import * as providerModule from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { useColors } from "../../../design/primitives/theme";
import type { ColorTheme } from "../../../design/tokens/tokens";
import { setWidth } from "../../../screens/app-shell/__tests__/width";
import * as counts from "../AlertCountsProvider";

// The Home tab's badge (Spec 30 section 14.9). The shell draws the tab bar now (NEXT-58), so the badge is read from
// the Home tab the person sees instead of from the options of the navigator's screen.

jest.mock("expo-router", () => {
  const Tabs = function Tabs({ children }: { children: React.ReactNode }) {
    return <>{children}</>;
  };
  Tabs.Screen = function Screen() {
    return null;
  };
  return { Tabs, usePathname: () => "/", useRouter: () => ({ navigate: jest.fn(), push: jest.fn(), replace: jest.fn() }) };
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

// The colours of the kit in the theme the layout is drawn in.
let kit: ColorTheme;
function Colors() {
  const colors = useColors();
  useEffect(() => {
    kit = colors;
  }, [colors]);
  return null;
}

const renderLayout = () =>
  renderIn(
    <>
      <Colors />
      <TabsLayout />
    </>,
    "light",
  );

const bar = () => screen.getByLabelText("Main navigation");
const tab = (name: RegExp) => within(bar()).getByRole("button", { name });

/** The colour behind the number of a tab's badge. */
const badgeColor = (home: ReturnType<typeof tab>, text: string) => {
  const number = within(home).getByText(text);
  const style = Array.isArray(number.parent?.props.style) ? Object.assign({}, ...number.parent!.props.style) : number.parent?.props.style;
  return style?.backgroundColor;
};

describe("the Home tab's badge (Spec 30 section 14.9)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setWidth(390);
    (providerModule.useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: null, server: null, pairing: null, retry: jest.fn() });
  });
  afterEach(async () => {
    await cleanup();
  });

  it("carries the unread count in the colour of the worst severity", async () => {
    mockCounts({ counts: { unread: 7, worst: "critical", newest: "al_7" } });
    await renderLayout();
    const home = tab(/^Home/);
    expect(within(home).getByText("7")).toBeTruthy();
    expect(home.props.accessibilityLabel ?? within(home).getByText(/unread alerts, worst critical/)).toBeTruthy();
    expect(badgeColor(home, "7")).toBe(kit.status.dangerFill);
  });

  it("is 99+ above 99 and warning-coloured for a warning", async () => {
    mockCounts({ counts: { unread: 100, worst: "warning", newest: "al_100" } });
    await renderLayout();
    const home = tab(/^Home/);
    expect(within(home).getByText("99+")).toBeTruthy();
    expect(badgeColor(home, "99+")).toBe(kit.status.warningFill);
  });

  it("is info-coloured for info", async () => {
    mockCounts({ counts: { unread: 2, worst: "info", newest: "al_2" } });
    await renderLayout();
    expect(badgeColor(tab(/^Home/), "2")).toBe(kit.status.infoFill);
  });

  it("is hidden at 0, while loading and when the PC has no alerts", async () => {
    mockCounts({ counts: { unread: 0, worst: null, newest: "al_7" } });
    await renderLayout();
    expect(within(tab(/^Home/)).queryByText(/^\d+\+?$/)).toBeNull();
    await cleanup();

    mockCounts({ counts: null, state: "loading" });
    await renderLayout();
    expect(within(tab(/^Home/)).queryByText(/^\d+\+?$/)).toBeNull();
    await cleanup();

    mockCounts({ counts: null, state: "forbidden" });
    await renderLayout();
    expect(within(tab(/^Home/)).queryByText(/^\d+\+?$/)).toBeNull();
  });

  it("shows the last count quiet, and names it so, after an error", async () => {
    mockCounts({ counts: { unread: 4, worst: "warning", newest: "al_4" }, state: "error" });
    await renderLayout();
    const home = tab(/^Home/);
    expect(within(home).getByText("4")).toBeTruthy();
    expect(within(home).getByText(/last count/)).toBeTruthy();
    expect(badgeColor(home, "4")).toBe(kit.text.muted);
  });

  it("changes no other tab", async () => {
    mockCounts({ counts: { unread: 4, worst: "warning", newest: "al_4" } });
    await renderLayout();
    for (const name of [/^Research/, /^Live/, /^Bots/, /^Menu/]) {
      expect(within(tab(name)).queryByText(/^\d+\+?$/)).toBeNull();
    }
  });
});
