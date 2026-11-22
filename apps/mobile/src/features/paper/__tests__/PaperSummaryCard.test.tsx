import React from "react";
import { render, fireEvent, waitFor } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { PaperSummaryCard } from "../PaperSummaryCard";
import type { PaperStatus } from "../../../api/types";
import { connectionStore } from "../../../connection/store";
import * as pairingApi from "../../../api/pairing";
import { useRouter } from "expo-router";

jest.mock("../../../connection/store");
jest.mock("../../../api/pairing");
jest.mock("expo-router", () => ({
  useRouter: jest.fn(),
  useIsFocused: jest.fn(() => true),
}));

describe("PaperSummaryCard (Spec 30 Section 6.10.2)", () => {
  const mockPush = jest.fn();

  const mockStatusData: PaperStatus = {
    session: {
      id: "p_406287ca",
      started_at: "2026-11-22T04:59:37Z",
      alpha: "mom_demo",
      params: "{}",
      profile: "binance_spot",
      feed: "dataset:sample_panel",
      interval: "60m",
      config: "{}",
      risk: "{}",
      max_order_value: 2000.0,
      max_orders_per_bar: 50,
    },
    control_state: "running",
    flatten_on_stop: false,
    stop_file: false,
    last_bar: new Date().toISOString(), // Fresh bar
    equity: 8578.57,
    cash: 16.96,
    drawdown: -0.1708,
    positions: [
      {
        symbol: "ETHUSDT",
        qty: 19.75,
        avg_price: 213.2,
        market_value: 4294.62,
      },
    ],
    counts: { bars: 7500, fills: 2673, decisions: 1478 },
    events: [],
  };

  let mockFetch: jest.Mock;

  beforeEach(() => {
    jest.clearAllMocks();
    (useRouter as jest.Mock).mockReturnValue({ push: mockPush });

    (connectionStore.load as jest.Mock).mockResolvedValue({
      scheme: "http",
      host: "127.0.0.1",
      port: 8765,
      token: "tok_123",
      deviceId: "d_123",
      deviceName: "Phone",
      serverName: "workstation",
      serverVersion: "0.1.0",
      homeLabel: "trading",
      pairedAt: "2026-11-22T00:00:00Z",
    });

    (pairingApi.me as jest.Mock).mockResolvedValue({
      name: "workstation",
      version: "0.1.0",
      home_label: "trading",
    });

    mockFetch = jest.fn().mockImplementation((url, opts) => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: true,
            schema: "vt.paper.status.v1",
            data: mockStatusData,
          }),
      });
    });
  });

  const renderComponent = async (fetchImpl = mockFetch) => {
    return await render(
      <ThemeProvider>
        <ConnectionProvider fetchFn={fetchImpl as any}>
          <PaperSummaryCard />
        </ConnectionProvider>
      </ThemeProvider>
    );
  };

  it("renders paper trading summary with session data and responds to tap", async () => {
    const { getByTestId, getByText } = await renderComponent();

    await waitFor(() => {
      expect(getByTestId("card-paper-summary")).toBeTruthy();
    });

    expect(getByText("Paper Trading")).toBeTruthy();
    expect(getByText("mom_demo")).toBeTruthy();
    expect(getByText("8,578.57")).toBeTruthy();
  });

  it("renders 'No paper session on the PC' when PAPER_ERROR is returned", async () => {
    const errorFetch = jest.fn().mockImplementation(() => {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve({
            ok: false,
            schema: "vt.error.v1",
            error: {
              code: "PAPER_ERROR",
              message: "there is no paper state. Start a session first.",
            },
          }),
      });
    });

    const { getByText, getByTestId } = await renderComponent(errorFetch);

    await waitFor(() => {
      expect(getByTestId("card-paper-summary")).toBeTruthy();
      expect(getByText("No paper session on the PC")).toBeTruthy();
      expect(getByText("Start one at the PC with: pbt paper start")).toBeTruthy();
    });
  });

  it("navigates to /paper when pressed", async () => {
    const { getByTestId } = await renderComponent();

    await waitFor(() => {
      expect(getByTestId("card-paper-summary")).toBeTruthy();
    });

    fireEvent.press(getByTestId("card-paper-summary"));
    expect(mockPush).toHaveBeenCalledWith("/paper");
  });
});
