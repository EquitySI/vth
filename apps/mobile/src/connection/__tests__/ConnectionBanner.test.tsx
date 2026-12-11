import React from "react";
import { render, fireEvent } from "@testing-library/react-native";
import { ConnectionBanner } from "../ConnectionBanner";
import * as providerModule from "../provider";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { CERTIFICATE_MESSAGE } from "../../api/errors";

jest.mock("../provider", () => {
  const original = jest.requireActual("../provider");
  return {
    ...original,
    useConnection: jest.fn(),
  };
});

describe("ConnectionBanner", () => {
  const mockRetry = jest.fn();

  const baseContext: providerModule.ConnectionContextValue = {
    state: "connected",
    pairing: {
      scheme: "http",
      host: "192.168.1.50",
      port: 8765,
      deviceId: "d_123",
      deviceName: "Phone",
      serverName: "workstation",
      serverVersion: "0.1.0",
      homeLabel: "trading",
      pairedAt: "2026-11-22T04:30:00Z",
    },
    server: {
      name: "workstation",
      version: "0.1.0",
      home_label: "trading",
    },
    meResponse: null,
    error: null,
    recentErrors: [],
    unauthorizedNotice: null,
    transport: null,
    pair: jest.fn(),
    unpair: jest.fn(),
    retry: mockRetry,
    clearNotice: jest.fn(),
  };

  beforeEach(() => {
    jest.clearAllMocks();
  });

  const renderBanner = async () =>
    await render(
      <ThemeProvider>
        <ConnectionBanner />
      </ThemeProvider>
    );

  it("renders nothing when state is connected, checking, or unpaired", async () => {
    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "connected",
    });
    const { toJSON: jsonConnected } = await renderBanner();
    expect(jsonConnected()).toBeNull();

    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "checking",
    });
    const { toJSON: jsonChecking } = await renderBanner();
    expect(jsonChecking()).toBeNull();

    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "unpaired",
    });
    const { toJSON: jsonUnpaired } = await renderBanner();
    expect(jsonUnpaired()).toBeNull();
  });

  it("renders warning banner when state is offline", async () => {
    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "offline",
    });
    const { getByText, getByTestId } = await renderBanner();
    expect(getByText("No network on this phone")).toBeTruthy();
    expect(getByTestId("connection-banner-offline")).toBeTruthy();
  });

  it("renders info banner when state is reconnecting", async () => {
    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "reconnecting",
    });
    const { getByText, getByTestId } = await renderBanner();
    expect(getByText("Reconnecting to workstation...")).toBeTruthy();
    expect(getByTestId("connection-banner-reconnecting")).toBeTruthy();
  });

  it("renders error banner with Retry button when state is unreachable", async () => {
    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "unreachable",
    });
    const { getByText, getByTestId } = await renderBanner();
    expect(getByText("Cannot reach workstation at 192.168.1.50:8765")).toBeTruthy();
    expect(getByTestId("connection-banner-unreachable")).toBeTruthy();

    const retryBtn = getByText("Retry");
    fireEvent.press(retryBtn);
    expect(mockRetry).toHaveBeenCalledTimes(1);
  });

  it("shows the certificate text with Retry when the PC presented another certificate", async () => {
    (providerModule.useConnection as jest.Mock).mockReturnValue({
      ...baseContext,
      state: "unreachable",
      error: CERTIFICATE_MESSAGE,
    });
    const { getByText, queryByText, getByTestId } = await renderBanner();
    expect(getByText(CERTIFICATE_MESSAGE)).toBeTruthy();
    expect(queryByText(/Cannot reach/)).toBeNull();
    expect(getByTestId("connection-banner-unreachable")).toBeTruthy();

    fireEvent.press(getByText("Retry"));
    expect(mockRetry).toHaveBeenCalledTimes(1);
  });
});
