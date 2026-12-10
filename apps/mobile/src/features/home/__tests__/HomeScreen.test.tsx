import React from "react";
import { render, fireEvent, act, cleanup } from "@testing-library/react-native";
import * as Linking from "expo-linking";
import { useRouter } from "expo-router";
import { HomeScreen } from "../HomeScreen";
import * as providerModule from "../../../connection/provider";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import * as alertCounts from "../../alerts/AlertCountsProvider";

jest.mock("expo-linking", () => ({
  openURL: jest.fn(),
}));

jest.mock("expo-router", () => ({ useRouter: jest.fn() }));

jest.mock("../../alerts/AlertCountsProvider", () => ({
  ...jest.requireActual("../../alerts/AlertCountsProvider"),
  useAlertCounts: jest.fn(),
}));

jest.mock("../ConnectionCard", () => ({ ConnectionCard: () => null }));
jest.mock("../LibraryCard", () => ({ LibraryCard: () => null }));
jest.mock("../../paper/PaperSummaryCard", () => ({ PaperSummaryCard: () => null }));
jest.mock("../../runs/LatestRunsCard", () => ({ LatestRunsCard: () => null }));

jest.mock("../../../connection/provider", () => ({
  ...jest.requireActual("../../../connection/provider"),
  useConnection: jest.fn(),
}));

const basePairing: providerModule.SafePairing = {
  scheme: "http",
  host: "192.168.1.50",
  port: 8765,
  deviceId: "d_dev_99",
  deviceName: "My Pixel",
  serverName: "trading-pc",
  serverVersion: "0.1.0",
  homeLabel: "main-workspace",
  pairedAt: "2026-11-22T04:30:00.000Z",
};

function mockConnection(pairing: providerModule.SafePairing | null) {
  (providerModule.useConnection as jest.Mock).mockReturnValue({ pairing });
}

const renderScreen = () =>
  render(
    <ThemeProvider>
      <HomeScreen />
    </ThemeProvider>
  );

function mockAlertCounts(value: Partial<alertCounts.AlertCountsValue> = {}) {
  (alertCounts.useAlertCounts as jest.Mock).mockReturnValue({
    counts: null,
    state: "ready",
    refresh: jest.fn(),
    ...value,
  });
}

describe("HomeScreen Docs quick action", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockAlertCounts();
    (useRouter as jest.Mock).mockReturnValue({ push: jest.fn() });
    (Linking.openURL as jest.Mock).mockResolvedValue(true);
  });

  afterEach(() => {
    cleanup();
  });

  it("opens the http tutorial URL when Docs is pressed", async () => {
    mockConnection(basePairing);
    const { getByTestId, queryByTestId } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("home-docs-button"));
    });

    expect(Linking.openURL).toHaveBeenCalledTimes(1);
    expect(Linking.openURL).toHaveBeenCalledWith("http://192.168.1.50:8765/tutorial");
    expect(queryByTestId("home-docs-hint")).toBeNull();
  });

  it("opens the https tutorial URL for an https pairing", async () => {
    mockConnection({ ...basePairing, scheme: "https", host: "pc.example.net", port: 9443 });
    const { getByTestId } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("home-docs-button"));
    });

    expect(Linking.openURL).toHaveBeenCalledWith("https://pc.example.net:9443/tutorial");
  });

  it("disables Docs and shows guidance when unpaired", async () => {
    mockConnection(null);
    const { getByTestId } = await renderScreen();

    const button = getByTestId("home-docs-button");
    expect(button.props.accessibilityState.disabled).toBe(true);
    expect(getByTestId("home-docs-hint")).toBeTruthy();

    await act(async () => {
      fireEvent.press(button);
    });
    expect(Linking.openURL).not.toHaveBeenCalled();
  });

  it("shows a hint instead of crashing when the link cannot be opened", async () => {
    (Linking.openURL as jest.Mock).mockRejectedValue(new Error("no browser"));
    mockConnection(basePairing);
    const { getByTestId } = await renderScreen();

    await act(async () => {
      fireEvent.press(getByTestId("home-docs-button"));
    });

    expect(getByTestId("home-docs-hint")).toBeTruthy();
  });
});

describe("HomeScreen alerts bell (Spec 30 section 14.9)", () => {
  const push = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
    (useRouter as jest.Mock).mockReturnValue({ push });
    mockConnection(basePairing);
  });

  afterEach(() => {
    cleanup();
  });

  it("puts the bell in the header with the unread count, in the colour of the worst severity", async () => {
    mockAlertCounts({ counts: { unread: 3, worst: "critical", newest: "al_3" } });
    const { getByTestId } = await renderScreen();
    expect(getByTestId("alerts-bell").props.accessibilityLabel).toBe(
      "Alerts, 3 unread, worst severity Critical"
    );
    expect(getByTestId("alerts-bell-badge", { includeHiddenElements: true })).toHaveTextContent("3");
  });

  it("opens the stacked /alerts screen when the bell is pressed", async () => {
    mockAlertCounts({ counts: { unread: 1, worst: "info", newest: "al_1" } });
    const { getByTestId } = await renderScreen();
    await act(async () => {
      fireEvent.press(getByTestId("alerts-bell"));
    });
    expect(push).toHaveBeenCalledWith("/alerts");
  });

  it("shows no badge at 0", async () => {
    mockAlertCounts({ counts: { unread: 0, worst: null, newest: "al_1" } });
    const { getByTestId, queryByTestId } = await renderScreen();
    expect(getByTestId("alerts-bell")).toBeTruthy();
    expect(queryByTestId("alerts-bell-badge", { includeHiddenElements: true })).toBeNull();
  });

  it("hides the bell when the PC runs a vth without alerts (FORBIDDEN_COMMAND)", async () => {
    mockAlertCounts({ counts: null, state: "forbidden" });
    const { queryByTestId, getByTestId } = await renderScreen();
    expect(queryByTestId("alerts-bell")).toBeNull();
    expect(getByTestId("home-docs-button")).toBeTruthy();
  });
});
