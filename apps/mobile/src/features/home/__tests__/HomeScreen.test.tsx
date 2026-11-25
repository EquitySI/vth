import React from "react";
import { render, fireEvent, act, cleanup } from "@testing-library/react-native";
import * as Linking from "expo-linking";
import { HomeScreen } from "../HomeScreen";
import * as providerModule from "../../../connection/provider";
import { ThemeProvider } from "../../../theme/ThemeProvider";

jest.mock("expo-linking", () => ({
  openURL: jest.fn(),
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

describe("HomeScreen Docs quick action", () => {
  beforeEach(() => {
    jest.clearAllMocks();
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
